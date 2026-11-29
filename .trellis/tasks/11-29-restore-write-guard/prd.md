# C6 Prerequisite — Stale-Page Write Protection

## Goal

Prevent an ordinary user's pre-restore page, queued command or in-flight request from silently overwriting the restored graph or treating a replacement row as its old target. This is an independent prerequisite of C6 restoration; it does not implement the restore engine.

## Background / Authority

- Human choices: protection before restoration; strict existing-tag validation for26 additional identity-sensitive management writes, including428 refusal of old unadapted clients. After Fable's final planning-ready GO, the human explicitly confirmed continuing on2026-11-29, authorizing implementation and `task.py start` of **this prerequisite only** in the isolated worktree. The later explicit instruction to execute the recommendation authorizes the minimal template/Word import BEGIN IMMEDIATE repair, accepting template-source IO inside the writer and contention up to the existing5000ms timeout; Word parsing remains outside. C6 engine/scheduling/restoration, deployment,8888/real data/config/credentials, separately provisioned browser runtime, dependencies/runners/CI and Git lifecycle actions remain unauthorized.
- Baseline `main=dcccf4f`; C1/C4/C4-followup/C2/C3 are integrated. Archived original C4 acceptance gaps are not retroactively closed.
- At the planning baseline, `backend/src/design_dependencies.py:32-53` had nineteen strict form/field writers; `backend/src/routers/projects.py:245-272` was a concrete management writer outside that list, and baseline §17 deliberately left unrelated management writes unchanged.
- Fable's independent static research and main's critical source checks are indexed in `research/write-boundary.md`:26 writer routes/hosts, justified exemptions, profile ownership and the existing-tag/incarnation choice. No runtime incident, race or rendered browser behavior was verified during planning.

## Requirements

| ID | Requirement |
| --- | --- |
| RWG-R1 | Classify every relevant browser design writer and source/destination scope: project metadata, visits/relations, dictionaries/options, units, order/delete, imports and copies. Lock down the26 identity-sensitive routes and reasoned exemptions; do not guess by HTTP verb or gate unrelated templates/accounts/reads/admin controls. |
| RWG-R2 | For the nineteen core and26 identity-sensitive writers, current authorization/resource/lifecycle/loaded-identity validation and mutation share one physical writer transaction. A racing restore follows a committed request or rejects the old request without partial design/binding or old-file deletion. Compensate only new unbound preparation; report failed cleanup honestly, without a disk-atomicity claim. Source-only imports follow R8 and retain their existing admission-time authorization boundary. |
| RWG-R3 | Authority comes from the exact editable response/seed, never an unrelated fresh GET. No automatic tag refresh, hidden overwrite, mutation retry, draft merge or force path. |
| RWG-R4 | Preserve drafts, queued ownership, context/auth lifetimes and success-only installation/history semantics. Rejections retain input with an explicit fresh-data path; old numeric IDs cannot redirect an old command to a restored replacement. |
| RWG-R5 | Keep owner/admin/Agent realms, per-route lifecycle and template rules. Core nineteen retain full revision gating;26 management writers compare project/incarnation in the same full If-Match tag and accept ordinary same-incarnation revision drift. Supply the fresh-incarnation/advanced-counter primitive that C6 must call atomically (C6 acceptance); old core editors cannot reviewed-overwrite or replay across a changed incarnation. No new header/tag format, logout scheme, global lock or Agent protocol. |
| RWG-R6 | C6 restoration stays blocked until the complete relevant classification/seed protection is implemented and accepted. Snapshot-only planning may continue; warning-only acceptance is excluded by the human choice. |
| RWG-R7 | Missing tags fail428 PRECONDITION_REQUIRED; malformed/foreign/pre-restore identities fail409 STALE_STATE on the26 new gates. No untagged compatibility bypass. Inventory/adapt old frontend/dist/desktop/external clients and verify paired backend/frontend artifacts before separately authorized rollout. |
| RWG-R8 | Project-detail/visits/matrix and existing library/form reads return coherent data+tag. Freeze editor/card/selection/drag tags; multi-projection commands require equal project/incarnation. Fresh-content creates, server-read new-project copies and source-only additive imports remain reasoned exemptions, not an arbitrary target-ID/import bypass. Template/Word imports acquire a physical writer before caching current target-library IDs and keep their resolution/DML in that transaction; preserve caller commit/rollback and source-only request semantics. |

## Acceptance Criteria

| ID | Testable result | Requirements |
| --- | --- | --- |
| RWG-AC1 | The exact writer/host/seed matrix uses research/write-boundary.md's explicit domain: projects/forms/fields/visits/codelists/units/import_template/import_docx plus export POST;67 declarations=19 core+26 identity+22 justified exemptions. Realm-excluded modules are named there; every routers/*.py module except __init__ must belong to exactly one declared domain/realm list (currently9+8). Future unlisted modules/unclassified relevant routes fail inventory tests; seeded-target import regressions separately guard additive semantics within unchanged handlers. | R1,R5,R8 |
| RWG-AC2 | RED-first raw-client and real file-backed races reject old identity-sensitive management/copy/old-ID commands without design/private/current-file damage; compensated preparation failures are observable. Current authorized same-incarnation commands still work. | R2,R5 |
| RWG-AC3 | Mounted/source tests retain dirty input, frozen seeds, queued ownership and departed lifetimes; parent refresh cannot upgrade an old buffer, mixed identities/missing seeds send no mutation. | R3,R4,R8 |
| RWG-AC4 | C4/C2/C3, isolation/import/copy/Agent regressions, actual diff/security review and comparable≥80% nondecreasing coverage pass; code evidence does not imply real browser acceptance. | R5,R6 |
| RWG-AC5 | Accepted contract/matrix is handed to C6 before restoration; any uncovered identity-sensitive path remains a blocker, not a warning. | R1,R6 |
| RWG-AC6 | All26 routes cover missing/malformed/foreign/rotated refusal, same-incarnation old revision success and existing lifecycle/error behavior with no partial design/current-file change. Recycle-tolerant routes still refuse missing/rotated tags with428/409; a current tag retains their prior behavior. Justified creates/imports/copies/reads stay compatible. | R1,R2,R5,R7 |
| RWG-AC7 | The rotation primitive commits/rolls back with its caller's synthetic design transaction and documents the same-transaction C6 graph handoff; full restore execution remains C6 acceptance. Core TARGET_CHANGED preserves input without overwrite/replay; C2 rotation admission is truthful. Rollout checks specify old-client428 and paired artifacts without bypass. | R4,R5,R7 |

## Dependencies / Exclusions / Planning Gate

Depends on integrated C4/C2/C3, not unimplemented C6 recovery. Its parent link to C6 is structural; C6 restoration depends on this accepted deliverable. Snapshot storage/jobs/retention/restore itself, C7/C8, full-system maintenance, new dependencies/runners/CI, production/8888, archive cleanup and publication remain out of scope.

`design.md`, `implement.md`, research and bounded manifests must pass Fable's delegated routine review and this lossless PRD convergence gate before separate implementation authorization and `task.py start`. External callers are not yet inventoried; that is a rollout/adaptation gate, not permission to inspect outside services. Only a genuinely new material product/risk choice returns to the human.
