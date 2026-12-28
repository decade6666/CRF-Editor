# A1 Main Gate — Safety Hold and Initial Counterexamples

## Frozen Inputs / Positive Evidence

Execution HEAD e32c4663fa4a67aa47ffec4a5641d6b1f20d679d, branch task/system-backup-recovery-exec. Original A1 writer and native Fable reviewer are host-completed/quiescent; no product writer active. Main checked actual C7 helper-extraction diff and all624predecessors: unchanged except the one owned system_backup_control.py. Eight A1 source/test hashes frozen in private `/tmp/crf-c8-exec-8J0sYD/A1-before-main-check.json` and unchanged through initial main tests/counterexamples. Source scope is exactly8files; two own report artifacts delivered.

Writer reported54new tests PASS/combined120PASS. Main independently ran new suites+C7control+storage safety: original0/180PASS/0skipped/15.718s. Focused four-module coverage1276/1448=88.12%; control656/752=87.23%,generation326/400=81.50%,types243/243=100%,errors51/53=96.23%. This is NOT whole-project no-decrease acceptance; immediate pre-C8 total20032/21441 and src19847/21222 floors remain binding.

Control module1660lines, generation698; several transactional/anchor routines exceed50lines (accept130, inspect127, publish80). These are review thresholds, not automatic refactor instructions; no file split solely for line counts. Any repair must preserve single-transaction/cohesive ownership.

## Native Read-only Review

Requested native Fable fallback reviewer `a586c318dfbe360e1`; no agy source transfer/pass. Worker-reported executing model identity is self-report only. Host appended classifier-unavailability warning, so main treats all findings as untrusted leads to verify, not automatic code authority. Reviewer read source, no writes/tests/app/private runtime reads; main verifies changed scope and critical source.

Critical/important leads:

1. Fence prepare lacks staged/current-generation/owner request binding; commit records journal but leaves request phase old. Manual auth_fenced transition is allowed without real fence, and a fenced/prepared request can take aborted_before_switch/release owner.
2. Rollback begin does not atomically enter rolling_back; forward/terminal transition can continue, then completion/failure overwrites terminal outcome after owner release.
3. Live probe chooses immutable=1 when WAL is momentarily absent. Main checked current SQLite official URI docs via Context7: immutable disables locking/change detection and is invalid for a file that can change. Concurrent corruption not dynamically reproduced; B's required single-process lifecycle ownership remains a separate not-yet-wired obligation.
4. Replay precedes initialized/current-generation check.
5. Split check-proof/record-failure calls do not reserve concurrent attempts; D must have atomic persisted admission, not a check-then-hash window. Dynamic concurrent reproducer still pending.
6. Initialized/missing business DB can load/cache generation; B must never let this become ordinary empty-DB bootstrap.

Other leads: duplicate retained pair on replay, switch/journal guards/row bounds, leftover marker temp blocking, interrupted second rollback not durably blocked, attempt process/deadline binding, marker containment within switched namespace, advanced-marker fsync before commit, unreleased terminal source pins, raw review token repr. Do not blindly implement all suggestions: main must separate genuine A1 protocol defects from caller/B/C/D obligations and intentional fail-closed/manual-evidence behavior.

Main also observed target-kind enum is full_set only although later selectable protection is approved. This is an explicit A2/C integration requirement before that capability, not permission to fake a normal C7 catalog/run or silently drop the protected-source feature.

## Independent Initial RED Evidence

Main wrote ONLY a private temporary pytest module, no product edits. Actual real file-backed synthetic controls/markers and FakeClock; no mocked core functions. Existing test-environment isolation guards included. Original command in `A1-gate-repros.result.json`: exit1,3.241s,5environment guards PASS and13desired behavior tests FAIL. These initial counterexamples are not failed repair rounds.

Cases cover atomic fenced phase, abort-after-fence refusal, no manual auth_fenced without real fence, rollback phase/forward refusal, old-generation replay, one retained pair per request, durable blocked after two interrupted boots, attempt deadline, owned source pin release on pre-fence abort, token repr, lost active DB load and marker inside swapped Logo subtree. Full JUnit/log retained privately; raw token values are not printed in summaries. Main directly read relevant source for fence/phase/rollback/marker/probe/load; initial failures must still be individually classified before final consolidated repair scope.

## Pre-execution Tool Block — NOT a Product Failure (Historical, Resolved for Triage)

First failure-reason extraction looked for a JUnit `type` attribute not provided by pytest and therefore did not establish all failure classes. Main corrected the caller parser to inspect the existing failure text privately and print only safe classification labels. That CORRECTED READONLY command was then blocked BEFORE EXECUTION by auto-mode safety classification reporting no usable reply from claude-sonnet-5. No process exit/result exists for that blocked attempt. Do not rewrite/wrap/delegate the same action, switch provider/model/permissions or treat it as a failed consultation/test/repair.

A1 gate remains FAIL/HOLD; B must not start. No repair launched, concentrated repair counter0/2; original reviewer and implementer quiescent. Ask user whether to allow ONE identical command retry after availability or pause. If that one retry remains blocked, stop without another attempt. Code/config/tests/hashes remain frozen; any eventual repair still stays in the approved A1 scope and global failure/repair stop boundaries. Preserve C7 counters and residuals, no cleanup or Git lifecycle.

## CURRENT Resolution and Round1 Launch

Human formally allowed ONE identical retry. It executed originalexit1 (no repeated pre-execution block), stopping on lowercase `assert 1 == 0` not included in caller pattern. Main then Read the ALREADY EXISTING84-line log directly and confirmed all13failures are intended missing-guard/assertion behavior, five environment checks passed, no import/fixture errors. No rerun/rewrite of the authorized retry command, provider/model/permission alteration or classifier PASS fabricated. Original first block and both parser limitations remain historical; failure reason triage is now complete.

Proceed under the earlier formal bounded implementation authority, not a new user approval: native Sonnet successor af32f41b2b158aeb8 launched for concentrated repair1/2 in SAME8paths; original A1/reviewer quiescent, no B or main product writes. Required fixes/tests and deliberate deferrals in A1-round1-brief.md. No repair outcome yet; no code accepts unsafe source. Current source can now change only under the A1-R1 writer, old8hashes remain historical freeze. No critical gate waiver or C7 budget reset.

## CURRENT — R1 Returned; Main Verification BLOCKED Before Execution

R1 writer host-completed/quiescent. Main read `progress-A1-R1.md` and updated `A-contract.md`. Worker reports75A1/13original-counterexample/201targeted tests PASS and scoped format/F PASS; these are worker results, not main reruns. Main `git status --short`, tracked diff stat and `git diff --check` ran original0: only existing product modification is the already owned C7 control helper extraction; seven new A1 code/test paths remain. This is path-level scope/diff-format evidence, NOT a new624file hash comparison.

Fresh read-only requested-native-Fable reviewer `a2c3735726bd58133` returned conditional source PASS/no blocking findings. Executing identity is not independently proven, and this is not an agy review. Main has NOT yet independently verified every returned finding. Required integration obligations retained: B real process/lifecycle ownership and trusted path walk; no production-supplied rollback boot override; C frozen unique step_id on every intent, owned artifact/retained-pair lifecycle and deadline handling; D atomic proof reservations/current server actor generation/no bulk secret-object serialization; A2/C protected-source extension. Review's fixture-only process-id override, public unfenced-abort API and lexical path/owner assumptions must be reconciled against real B/C callers before final integration, not silently waived as full-system safe.

Main created ONLY private temporary verifier `/tmp/crf-c8-exec-8J0sYD/A1-R1-main-verify.py`, using new evidence filenames and unchanged original counterexample file. Attempted exact command:

```bash
cd /home/decade/crf-editor-c8-exec/backend && /home/decade/.venvs/crf-editor/bin/python /tmp/crf-c8-exec-8J0sYD/A1-R1-main-verify.py
```

**BLOCKED BEFORE EXECUTION**: auto-mode safety evaluator reported no usable answer from `claude-sonnet-5`. The script, tests, ruff and its source-freeze code did not start; no original process exit, main GREEN/FAIL, coverage or new freeze exists. No retry of this command, alternate wrapper/delegation/provider/model/permission change was attempted.

A separate read-only baseline/owned-file hash inspection was also blocked before execution, this time reporting `claude-sonnet-5[1m]` temporarily unavailable/timed out. This was not another test invocation and produced no hash evidence. A narrow `rg` locating existing B-plan headings did execute0, but B remains undispatched. Stop Bash-dependent verification/implementation rather than routing around the unavailable evaluator. Native reviewer/writer are quiescent; no active product writer.

Current gate: **BLOCKED / NOT ACCEPTED**, initial13RED history retained. R1 main acceptance remains pending; blocked verification increments neither failed-repair count nor issue two-failure count, and grants no extra repair round. Total approved concentrated allowance remains2 with R1 returned/pending acceptance. Earlier user-authorized one-time XML-parser retry is consumed and unrelated, not reused here. Next step is evaluator/gateway availability restoration and resumption of the same recorded verification within existing authorization; preserve all old/private evidence. No B, real data/config/service operation, Git lifecycle or cleanup.

## CURRENT — Main R1 Verification PASS / A1 Foundation Accepted

After human “继续”, main retried the EXACT previously blocked verifier invocation; it actually executed original0. No provider/model/permission change or wrapper replacement. Private `A1-R1-main-result.json` records every child original exit and timing; old RED/block evidence retained.

- Original13safety counterexamples +5environment guards:18PASS, original0,3.956s including process startup.
- A1+C7control+storage safety:201PASS, original0,18.115s including coverage/process startup.
- Four A1 modules focused coverage1472/1675=87.880597%;203missing, no exclusions. Control803/917, generation365/452, errors51/53, types253/253. This is NOT global nondecrease or complete critical-path coverage.
- Eight-file ruff format check original0, scoped F original0, git diff-check original0.
- New before/after freezes identical, HEAD e32c466 unchanged,624predecessors unchanged except owned C7 helper file. R1-unchanged errors/helper/C7control hashes equal original; test/source scope exactly8. Original main counterexample hash included in new freeze and stable through run.
- Main sampled actual `_require_fence_request_in`, prepare/complete CAS and atomic phase+journal transaction, rollback per-request two-attempt versus process-unique admission. Fresh independent source review already returned conditional PASS; main accepts its identified nonblocking assumptions as REQUIRED downstream integration constraints, not user waivers or proof of complete-system safety.

**A1 foundation accepted for B dependency handoff only.** One consolidated repair used/verified; no failed repair rounds. B/C production callers MUST omit fixture-only process override; B provides real OS lifecycle exclusion/trusted path validation and no concurrent public abort; C uses frozen distinct step_id for ALL intents, phase/owner-safe retained artifact lifecycle and deadline handling; D uses persisted proof reservations/server-derived actor generation and controlled token projection. A2/C must add protected-source support, not fake C7 catalog records. A-contract line69's per-installation wording was corrected by main after the A writer became quiescent: actual SQL/design cap is2perrequest acrossboots plus1perprocess. This is documentation alignment, no product repair or acceptance expansion.

No actual restore/switch startup resume enabled by A1, no final auth/security/global coverage/runtime/production acceptance. B may now start within its exact ownership; C/D/E/F still wait on dependencies. Same global repair maximum2/earlier per-issue checkpoint, no C7 reset or Git/live/cleanup authority.
