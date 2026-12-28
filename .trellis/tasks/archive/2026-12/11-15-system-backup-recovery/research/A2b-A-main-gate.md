# A2b-A Main Gate — FAILED / Repair Authority Exhausted

2026-12-18. Current child C8 remains IN_PROGRESS, NOT accepted. A2b-A additive registry delivery is NOT accepted. No code writer/reviewer/command remains pending. Main has not dispatched a corrective implementation or C/B integration. Earlier A2a/R1/static-inventory acceptance remains valid for its frozen inputs, not for these newly delivered APIs.

## Independent scope and source evidence

Execution `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`, HEAD/base `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`; all C8 code remains uncommitted. Main independently compared exact hash-matched preimages, not git HEAD for untracked files:
- Only existing control.py/types.py changed and the expected new `test_system_recovery_control_artifacts.py` appeared.
- 644 nonowned inputs, SIX private C probes and TWO prior main oracles unchanged. Main source AST: only existing `record_retained_pair` changed (mechanical pair-insert extraction); no old method removed. Fence helper unchanged.
- Main handoff evidence `/tmp/crf-c8-exec-8J0sYD/A2b-A-main-handoff.json`, exact delta `A2b-A-main-diff.patch`.
- Acceptance freeze `A2b-A-main-acceptance-before.json`:647sourceinputs/SIXprivateC/THREEmainoracles. The later TWO-case security reproducer is additional immutable outside-tree evidence; it is not silently inserted into the older freeze.

Delivered hashes: control8476250d06f39f5ef2bbcac8cafa92a4f9d6aaecd1be46e10d0154bf634b2fba; types858557a2367fafbe74ca0802aed5b58eb9f01ff0ae2b795b6e977874e666f000; newtest6c7ccb3ff0fd914b4530f96b267d504775500a10be172aa259565b9ac0f95bce.

## Judgments and privacy

Generic-only agy `br9qj86v2`: actual83.347s, initial300sCLI/320scaller,1648UTF8bytes, original0, one proper result dictionary/SUCCESS/full response, stderr0/malformed0/recognizedtool-events0. Existing nonproject `/tmp` context, session-only strict denies/slash disabled/single stdin event; no code/diff/log/project identifiers transferred. It supports independent metadata-only acceptance ONLY if invariants actually hold, preserving typed storage/lifecycle/unknown errors rather than hiding all as content failures, and explicitly says judgments grant no new repair/tool/live/deletion/publication authority. Client's default executing model identity is unverified.

Private source cannot transfer under standing consent. Requested-local-Fable `a7dcdbe1fa26fb143` therefore performed the authorized source/security fallback: plan84lines+actual752line delta and targeted context, seven lookups/eight exposed tool calls, no writes/tests/runtime. It found two concrete leads. Main then read the exact affected methods and independently executed reproductions below. This is not an agy source pass or proof of executing model identity. Reviewer DDL numeric literal display limits and unreviewed commit tests remain limits, not PASS claims.

## Main independent runtime — FAIL

Command (via existing hermetic wrapper, cwd execution backend, existing venv, proxies unset, background jobs disabled, no real data/services):

```bash
/tmp/crf-a1-pytest.sh \
  /tmp/crf-c8-exec-8J0sYD/test_A2b_A_main_postreview.py \
  /tmp/crf-c8-exec-8J0sYD/test_A2b_A_main_security_repros.py \
  tests/test_test_environment_isolation.py \
  -c pytest.ini -p no:cacheprovider -q --tb=short \
  --junitxml=/tmp/crf-c8-exec-8J0sYD/A2b-A-main-preflight-result.xml \
  --basetemp=/tmp/crf-c8-exec-8J0sYD/A2b-A-main-preflight-basetemp
```

Original exit1,2.582s:10cases =8PASS +2FAIL,0errors/0skips. Both failures are DID NOT RAISE, not fixture/import failures. Persisted log/XML/JSON use `A2b-A-main-preflight-*`. Security reproducer SHA256629164bee9a39cd4266c1c6ed4c3742facc4712c99504d0638613864192cc50c. Positive independent cases cover second-connection atomic visibility of lazy schema/pair/intent/start, SELECT-only missing-registry reads and idempotence, refusing an unbound legacy pair without DDL, and refusing to heal an intent after the old phase API advances it; five existing isolation guards pass.

### Confirmed failure 1: fresh registration accepts an old protection-start window

Source control2097–2157 checks an existing artifact or pair, but no previous protection_started when both are absent; context2031–2077 checks fence events only. Old C678 legitimately appends protection_started BEFORE capture and before its much-later pair registration. Reproducer: valid owned quiescent request -> append old public protection_started -> call fresh register. Expected conservative migration refusal with no DDL/pair/journal writes; actual registration succeeds and appends another start, opening a legacy-start ownership-adoption window.

This proves metadata acceptance/duplicate-event behavior, NOT that real unknown files were adopted in a running restore. A's API is internal and C's future caller MUST still prove paths absent before fresh intent; that missing runtime integration is not waived. The source finding must be closed conservatively or any proposed contract narrowing explicitly reviewed; the current delivered safety contract is not accepted by assuming the future caller will conceal the conflict.

### Confirmed failure 2: artifact read accepts a different active protection identity

Source control583–588 checks pair/request IDs and the pair's individual shape but not the active pair's protection_id against the artifact. Reproducer: register intent -> old unchanged public activate_retained_pair with another valid protection_id -> get_protection_artifact. Expected STORAGE_INVALID for contradictory binding; actual getter returns the intent. This is a delivered strict-binding defect even though old activation intentionally remains untightened in this additive stage. Fixing the old public activation behavior is NOT authorized by this finding.

No actual data loss, live restore, source eligibility, or public exploit is claimed. New APIs remain unused by C/B/C7 and no recovery route/coordinator was enabled.

## Worker evidence, honestly distinct from main verification

Worker's persisted final focused run: original0,238PASS/0errors/skips. Its coverage JSON reports control1331/1514=87.9128%, types289/289=100%, errors54/56, total1674/1859=90.0484%,0excluded. The recorded control ratio exceeds accepted prior1073/1238. Main inspected these retained results, but did NOT independently reproduce coverage and does not certify global nondecrease.

Actual attempt history inspected by main:
- RED pre-product36FAIL/0errors, original1; recorded product preimage hashes match the main freeze. These are missing-behavior failures, not fixture errors.
- First GREEN36cases had TWO own-test defects: an expected journal count omitted a legitimate explicit staged transition, and a helper received protection_id twice. Original1 preserved. GREEN2 original0/36PASS; GREEN3/4 original0; coverage runs233/233/final238PASS all original0. This is not four failed repairs or a two-failure checkpoint.
- Five later hardening cases were added after initial GREEN without separate RED. This TDD deviation is retained.
- Worker scoped format/F/diff original0 reported/persisted; supplemental new-file diff check original1 with empty log, apply-check original1 because the file already exists. They are not silently PASS; no repair of product by applying a patch occurred. Main driver format/F/full regression remains NOT RUN.
- Worker reports two transient classifier blocks followed by unchanged retries. Main did not perform/replay those blocked invocations and cannot certify strict block-handling compliance from that report. Successful later tool execution does not erase earlier BLOCKED attempts or grant broader permission.

## STOP / bounded next proposal, NOT authorized implementation

Current eight historical corrective allowances remain consumed; no automatic ninth. The approved original A2b implementation was not itself a ninth correction. These are its FIRST independent source/runtime acceptance failures; no corrective attempt has been dispatched, and two failing test cases do NOT mean two failed repair rounds. Nevertheless the explicit cumulative repair boundary already requires stopping; the active complete-child goal/model advice cannot reset it. No dependent C/B work bypasses a failed prerequisite.

A minimal further corrective proposal would own ONLY current control.py and its new artifact-test module: refuse an unbound old protection-start history before any fresh registration writes, and reject active pair/artifact protection-ID contradictions on decode; keep old public pair/phase/activation/fence behavior and types unchanged. Preserve both immutable main reproductions, all old assertions/oracles, lazy/read-only/atomic/cap/unknown outcomes, and independently rerun the affected regression/coverage gate with the original floors. Broader state tightening or further paths require separately scoped review/authority. This is a proposal, not new write authority.

NOT RUN by main: prepared full recovery/C7/C6+coverage/format/F driver (intentionally withheld after confirmed preflight failure), whole backend/frontend/build/global coverage/browser/native/production/opt-in measurements. No coverage threshold, timeout, negative control or scope was changed to hide failure. All temporary evidence and worktrees retained; no Git/deploy/live data/config/accounts/services/8888/systemd/deps/settings/deletion/cleanup/private upload.
