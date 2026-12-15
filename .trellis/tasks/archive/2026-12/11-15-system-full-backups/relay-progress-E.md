# Relay Progress — Slice E (frontend)

- timestamp: 2026-12-14T15:45Z
- state: complete-quiescent (round9 E1)
- prior: round1/round3 E1–E3 complete-quiescent (see evidence dirs /tmp/c7-round3-E-*/)

## Round 9 (E1 only, exactly3 owned paths)
- Files: useSystemBackups.js, tests/systemBackups.test.js, tests/component/SystemBackupsPanel.spec.js.
- Fix: isSetProject.incarnation + isRecordDetail.project_incarnation now use existing strict isHex32 (^[0-9a-f]{32}$); no coercion; integer project_id + other contracts/lifecycle unchanged.
- Fixtures: both owned files corrected integer incarnation:3 / project_incarnation:3 -> true HEX32.
- Tests: two-field valid/invalid matrix (integer/upper/short/long/space/empty/null/missing) + realistic component list/detail browsing; negatives prove non-hex project page / integer detail not published.
- RED (before fix): node --test systemBackups.test.js exit1 (4 fail); npm run test:component SystemBackupsPanel.spec.js exit1 (5 fail).
- GREEN: node --test systemBackups.test.js useApiSystemBackupDownload.test.js exit0 (32/32); npm run test:component SystemBackupsPanel.spec.js SystemBackupsHost.spec.js exit0 (22/22, 2 files).
- evidence: /tmp/c7-round9-E-FcPSvtC0/ (before/after hashes, red/green logs, self-check).
- omissions: no full npm test/build/lint/install (coordinator); no browser/service/real data (C5); no coverage run.
- blocker: none. HEAD f96a75a; only own3 files changed by this round; no extra copies/deletes.
- next: quiesce for main D/E recheck and acceptance.

## Round 11 (fresh policy generation0, exact3-path repair)
- Authority: current round11 brief supersedes historical round9 scope/model text for this repair; existing task worktree/HEAD retained.
- [x] Read current brief, F blocker, own task artifacts and relevant frontend conventions.
- [x] Add durable validator matrix and real mounted fresh0→preview0→confirmed PUT0→accepted1→reload regression; record RED before production edit.
- [x] Change only policy-response generation predicate to existing isCount; agreed targeted checks passed; returning evidence and quiescing.
- Files modified: frontend/src/composables/useSystemBackups.js (one predicate); frontend/tests/systemBackups.test.js (correct old0-invalid defect, strict safe-integer matrix, preserved policy-body validation); frontend/tests/component/SystemBackupsPanel.spec.js (actual panel/composable save/reload and exact generation0/preview-bound requests, deferred explicit confirmation, no retry).
- RED before production edit, original exit1 each: `node --test tests/systemBackups.test.js tests/useApiSystemBackupDownload.test.js` (33pass/1fail); `npm run test:component -- tests/component/SystemBackupsPanel.spec.js tests/component/SystemBackupsHost.spec.js` (22pass/1fail). Failures: zero rejected by validator; real policy UI unavailable instead of version0. Before GREEN corrected the new input selector to existing direct data-test convention; no setup-error run or additional repair round.
- GREEN same exact commands, original exit0 each: node34/34; component23/23 in2files. Existing DesignerWordPreview.vue Vite table-nesting warning retained, not modified/suppressed. Narrow git diff --check exit0, but these3paths are untracked so Git whitespace diff cannot inspect their content; main owns actual snapshot diff/scope acceptance.
- Evidence: /tmp/c7-round11-E-gkISGf/{red-node,red-component,green-node,green-component}.{log,exit}; hashes-before.txt, hashes-red.txt, status-before.txt, final-evidence.json/status-after.txt. HEAD f96a75ad1f7ee6506177b4713e69f9380cc9f090 unchanged, branch task/system-full-backups.
- Omissions: full tests/build/lint/coverage, browser/native/platform/real data NOT RUN; coverage threshold/baseline not measured; held-back main probe NOT RUN/read/edited. No helpers/external transfer/Git mutation/dependency/config/backend/host/panel production/F edits or cleanup. No new blocker; no final acceptance claim. Quiescent after evidence capture; next main actual3file diff/held-back probe/recheck, then main decides F resume.
