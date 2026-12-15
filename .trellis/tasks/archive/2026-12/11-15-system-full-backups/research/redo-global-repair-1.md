# C7 Global Repair Round 1 of 2 — A Seam Blockers

## Authority / Counter

Main verified and consolidates the following in-scope blockers to the original slice A owner, before B/C/D consume its unfinished contract. This early return consumes **global round1/2 across all six slices**, not a private A budget. Product constraints/paths do not expand. E uses the frozen HTTP contract only and may continue; no backend dependent launches. Main does not implement fixes. This is a structured security/consumed-contract check, NOT task-wide independent testing or final audit.

A original lifecycle completed (`a17c66de5463dc766`); main checked actual allowed paths/config diff/public interfaces, read owned-test output86passed and reproduced failures synthetically. Source unchanged by main. No new Critical production incident observed; F1 is a blocking private-storage path integrity defect before any product enablement. Live system/real data not accessed.

Before repair11owned files copied/hash-verified to `/tmp/c7-redo-global-round1-before-wb04rk6u`, A-state SHA256 `164b81d9b052d8b31540417b3a0d3cac571ccafe1e34a97703e3a94ff0e8aaa1`. Full git status captured as CONTEXT ONLY because E remains active, not an integrated freeze. Main synthetic reproduction evidence `/tmp/c7-main-A-seam-check-9l3ztc27/report.json`, process exit0 with explicit expected-vs-actual failures (initial reproduction, not a failed repair round).

## F1 — ControlStore bypasses validated private root

- Anchor `backend/src/services/system_backup_control.py:264–270,294–321` versus storage `backup_root:73–98`.
- `initialize()` directly mkdirs `_root` and connects `self.path`, without using root/ancestor/overlap/no-follow/private-file validation; chmod failure silently passes. Caller-visible ControlStore is the documented entrypoint and cannot assume D/C previously invoked another storage API.
- Synthetic configured backup-root symlink to another temp directory: initialize accepted and created control.sqlite3 through that symlink. Expected refusal with no writes to target. Also cover existing control DB link/hardlink/nonregular identities and overlap restrictions. Preserve safe startup on supported platforms, truthful refusal if safety capability is missing; no blanket catch-success or path leak.
- Required fix: use the validated private-storage boundary for ALL control initialization/access with no-follow/identity/ancestor safety appropriate to the approved contract, reject before unintended writes; ensure failed validation or permission establishment is not masked. Do not add new files/dependencies or weaken unrelated storage checks.
- RED first: own control/storage suites must reproduce root symlink and control-file link/unsafe identity and prove target bytes unchanged; GREEN then own regressions.

## F2 — Closed manifest cannot represent promised capture provenance

- Anchor `backend/src/services/system_backup_manifest.py:80–116,170–201`; accepted parent design §5 and frozen seams require source app/renderer/schema/installation, system/manual actor, schedule provenance, actual capture interval, all captured project lifecycle/current incarnation, faithful pre-addition image identity/hash versus final recovery DB, and record/original references.
- Current closed BackupManifest has only set/run/origin/times/app/schema/database/entries/records. No typed fields/validated reference for essential installation+project lifecycle/renderer/actor/source-image provenance. C cannot extend A-owned manifest or parse unknown keys without violating ownership/closed-schema rules. Zero-active/zero-record cases still need provenance.
- Required fix: complete the approved closed producer/consumer manifest contract within A-owned modules/tests, using bounded canonical typed metadata or an explicitly validated owned sidecar reference (do not move the requirement into D/live DB or invent an unvalidated arbitrary metadata blob). Preserve logical paths/hashes/caps, exact source/final identity distinction and legacy/free-text/ID values. Freeze actual field signatures on return for C/D.
- RED first: zero-active and recycled/unowned project metadata, manual/system provenance, schema/render/installation/source-final hashes, missing/extra/invalid metadata/duplicate lifecycle IDs and round-trip; enforce bounds without truncation.

## F3 — Full and C8 restore owners are not mutually exclusive

- Anchor `backend/src/services/system_backup_control.py:416–432,441–476`; owner key is kind, active_full filters only full. `acquire_active_owner(restore)` followed by `claim_manual` succeeds.
- Main synthetic reproduction created a restore owner then admitted a new full run. Expected409busy and no new run. The approved primitive is **one common active full/recovery owner**, not one owner per kind; future C8 handoff depends on this now even though C8 engine is out of scope.
- Required fix: enforce one total operation owner transactionally (closed accepted kind/id), same-owner replay semantics explicit; manual/scheduled/retry claims must honor it, terminal/error/restart release/reconcile accurately. Do not use a process-only mutex or implement actual restoration.
- RED first: both operation orders, concurrent separate connections, manual/scheduled/retry while restore-owned, same-owner replay, other-owner release refusal/preservation and atomic failures. No orphan runs/due claims on conflict.

## Verification / Return

Fix ONLY F1–F3 within the SAME11A paths plus `relay-progress-A.md`; task docs, main repair record, all B–F source/progress read-only. No new ownership or shell/provider/permission bypass. Re-run owned four new suites+test_test_environment_isolation and existing test_config/test_design_quick_policy_config in isolated temp/cache; preserve original exits, RED/GREEN evidence and coverage omissions. Provide actual allowed paths/contract summary and evidence directory, then quiesce. Initial self-check/test pass claims do not establish these fixes. Main rechecks these original success criteria; unresolved per-issue repair counts begin from these newly reproduced issues, no claim that old unknown internal history was zero.

No task-wide T/final R before all A–F successful return. If scope/safe-file capability cannot satisfy F1 or manifest contract needs unowned edits, stop with precise question. No extra model/session/round, new dependencies, production/browser/real data or Git lifecycle actions.
