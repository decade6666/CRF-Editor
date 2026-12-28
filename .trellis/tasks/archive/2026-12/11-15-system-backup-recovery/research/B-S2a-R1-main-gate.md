# B-S2a R1 Main Gate — ACCEPTED (unused live baseline only)

## Current

Main ACCEPTS S2a/R1 as an UNUSED read-only live-baseline primitive. It does not capture drain proof, reopen admission, run at startup, select sources, clean artifacts or complete C8. First repair resolves all three independently reproduced defects. No writer/tester/reviewer/command active for this scope. S2b exact-plan review separate and pending.

## Scope / freeze / actual diff

Worktree `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`, HEAD `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`; existing uncommitted C8 product work preserved. Frozen R1 plan `e2a57b5d274c3a9234e83cdad19c44beac30bb90bcef57fab250128c5ee4bcc9`. Freeze656sources/SIX C/NINETEENmainoracles/two preimages/status. Final maintenanceSHA `2d17d454e13d7bd013187b39abc581932d0da9a1b00969ce77f70d666ff198fd`; testSHA `e81a588f71bf3440593d1481aa8eec929e046bee4fe08ad280f2c5f9a6914ca3`.

Main audit original exit0: only `_baseline_validate_layout`, `_baseline_open_chain`, `_baseline_hash_database` changed relative to S2a handback; all pre-S2a nodes/imports unchanged; only old resource tracker strengthened plus five appended parametrized test functions;654nonowned/SIX C/NINETEENoracles/HEAD/status stable. Main read all three actual source diff hunks. No S2a adoption/caller change.

## Main independent tests

Evidence `/tmp/crf-c8-exec-8J0sYD`, no cleanup:
- Original18 probes + review7 probes: **25 PASS**, original exit0,0.51s.
- Review-probe original RED v3 preserved:5FAIL/2PASS, exit1 (two // bypass cases, close-release-EIO leak, zero/nonzero extra DB read; aggregate cross-root filecap and enumeration deadline were already passing controls). V1/v2 refinement preserved; RED is reproduction, not failed product repair round.
- Fresh independent tester: new module106PASS exit0/0.48s; configured Ruff before/current original exit1 each, same10 diagnostics by code/message/source-line multiset; deltaPASS, absolute configured lint retained preexistingFAIL. No coverage claim from this tester.

## Full repaired gate — PASS (original aggregate0)

```bash
cd /home/decade/crf-editor-c8-exec && /home/decade/.venvs/crf-editor/bin/python -I /tmp/crf-c8-exec-8J0sYD/B-S2a-R1-main-prepare-gate.py && /home/decade/.venvs/crf-editor/bin/python -I /tmp/crf-c8-exec-8J0sYD/B-S2a-R1-main-verify.py
```

All children original exit0, no timeout:

| Gate | Actual | Seconds |
| --- | --- | ---: |
| Recovery/auth/isolation/probes + coverage | 947 PASS /0skip | 300.935 |
| All C7 | 623 PASS | 225.850 |
| C6 callers | 463 PASS +25 default measurement SKIP | 65.564 |
| Ruff format | PASS | 0.032 |
| Ruff F-only | PASS | 0.032 |
| git diff --check | PASS | 0.017 |

Eleven-module **7122/8092**, original4maintenanceexcluded lines (unchanged); all modules>=80%, all immediate pre-R1 ratios held, new executable missing=[]; before/after inputs/status equal.

| Module | Covered/statements | Missing | Excluded |
| --- | ---: | ---: | ---: |
| maintenance |1066/1130|64|4 historical |
| artifact_inventory |230/230|0|0|
| artifact_projection |612/637|25|0|
| control |1397/1569|172|0|
| errors |54/56|2|0|
| generation |376/458|82|0|
| protection |468/537|69|0|
| service |1633/1996|363|0|
| storage |549/655|106|0|
| types |364/364|0|0|
| verify |373/460|87|0|

## Fresh source/security review — GO

Requested-Fable reviewer a1072768: source diff exactly3functions, test tracker+five appended tests only. All4lexical //anchors refused before traversal, overlap checks retained. Target→parent→independent-current_fd cleanup even on actual target release+EIO, no retries; tests track acquisition lifetime rather than recycled numeric sets and assert milestones outside generic catch. DB reads bounded to initial remaining length, no EOFprobe/zero-size read; persistent growth still refused by fstat/named checks. Cross-root filecap isolated from directory limit, enumeration deadline tests reach real iterator. No blocking defect or weakened assertion. Optional LOW evidence strengthening (test timeout-cause identity) retained unfixed; no observed failure.

Worker evidence: regression RED9FAIL/2PASS exit1; focused11PASS; targeted225PASS; equivalent targeted missing66 vs full64 distinction preserved; worker test correction for zero-size requested-list expectation recorded, not product repair failure. Main does not use labels/self-report as verified model identity.

## Remaining boundaries

S2b actual drain-baseline capture/lock binding, audit/readiness and Q4 staged-history refusal (including all-zero edge) still OPEN. Startup/durable baseline, new drain with retained artifacts, stage/old/temp provenance, sources/coordinator/API/UI and Fglobal/frontend/browser/native/production remain OPEN/NOT RUN. Stat-only managed files are not content proof, observation not atomic/ABA proof. AgyNOTRUN priorprivacy-safe invocationunavailable. No Git/live/config/settings/deps/cleanup/private transfer. This bounded first repair is resolved; original source-review NO-GO and initial gate results remain in B-S2a-main-gate.md.
