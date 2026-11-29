# Restore Write Boundary — Static Research and Planning Decisions

## Provenance / Authority

Source baseline `main=dcccf4f`, unchanged product source in the isolated planning worktree. Fable's independent read-only follow-up identified the26 additional writers, their frontend seeds and a restore-incarnation design. Main verified route declarations, the current nineteen full gates, tag/identity functions, profile transaction/file ordering, C2 publication checks and additive Word-import implementation. These are source observations, not runtime/race/browser tests.

The human chose protection before C6 restoration and separately accepted strict existing-tag validation, including428 refusal of old unadapted clients. This authorizes planning, not code/start/deploy/services/credentials/real-data/restore/cleanup/Git actions. External clients are not inventoried; inventory/adaptation and paired backend/frontend artifacts remain rollout gates. Fable's recommendations cannot supply operational authority.

## Verified Foundation

- `backend/src/design_dependencies.py:32-53,95-109,148-151`: nineteen complete-tag writers, limited resource resolution and explicit passthrough outside the registry. `projects.py:35`/`visits.py:32` currently lack DesignRoute.
- `backend/src/services/design_revision_service.py:46-72`: tag is quoted `crf-design-v1:p<project>:<hex32-incarnation>:r<counter>`; current C6 helper advances only the counter. Current §17 handoff at1335 must be amended, not falsely described as already rotating.
- `frontend/src/composables/designRevision.js:100-117`: existing projectDesignIdentity/assertSameProjectDesignIdentity hard-refuse differing identities with TARGET_CHANGED, without allowing reviewed overwrite; same-project ordinary ID/OID reuse remains explicitly unverified.
- `backend/src/services/design_baseline_service.py:159-161`: C2 publication already refuses a changed identity prefix. `routers/design_baselines.py:90-123` performs preflight/fresh admission; `design_baseline_state_service.py:26-52` owns shared project_history_access versus exclusive project_history_removal. C6 must select the exclusive boundary for replacement, not assume ordinary shared access is exclusive.
- `backend/src/services/project_profile_service.py:22-29,43-75`: get_plain_session profile path prepares new Logo data, owns commit, compensates new files on failure and removes the old file only after success. A second generic writer connection would self-block; typed single-session authority is essential.
- `backend/src/routers/import_template.py:109-140`: imported IDs are source/template selections. `backend/src/routers/import_docx.py:99-110,268-324` takes temp_id/form indices, not target row IDs or old overrides; `docx_import_service.py:1250-1339` parses the source and creates distinctly named new forms using live dedup context. Exemption depends on retaining additive behavior, not merely having an owner-bound temp_id.

## Exact Additional Identity-Sensitive Writer Matrix

Paths are relative to `/api`; preserve the actual `{form_id:int}` route converter when matching the registry. Each row requires current target-project authorization/membership and one physical mutation transaction. Profile is included in the26 behavioral matrix but uses its own correctly owned Session rather than a second DesignRoute writer dependency.

| ID | Method / route | Backend anchor | Frontend initiating seed (Fable source map) |
| --- | --- | --- | --- |
| N01 | PUT `/projects/{project_id}/profile` | `backend/src/routers/projects.py:245-272` | `ProjectInfoTab.vue:11,64,160`; coherent detail, not App list+fresh tag |
| N02 | PUT `/projects/{project_id}/visits/{visit_id}` | `backend/src/routers/visits.py:83` | `VisitsTab.vue:202` editor |
| N03 | DELETE `/visits/{visit_id}` | `visits.py:123` | `VisitsTab.vue:210` selected/card row |
| N04 | POST `/projects/{project_id}/visits/batch-delete` | `visits.py:140` | `VisitsTab.vue:227` frozen selection |
| N05 | POST `/projects/{project_id}/visits/reorder` | `visits.py:157` | `VisitsTab.vue:122,139,157` drag/ordinal seed |
| N06 | POST `/visits/{visit_id}/copy` | `visits.py:173` | `VisitsTab.vue:241` selected source row |
| N07 | POST `/visits/{visit_id}/forms/{form_id:int}` | `visits.py:266` | `VisitsTab.vue:259,321` single-visit add/matrix check |
| N08 | PUT `/visits/{visit_id}/forms/{form_id:int}` | `visits.py:302` | No current UI writer; legacy/direct clients still covered |
| N09 | POST `/visits/{visit_id}/forms/reorder` | `visits.py:340` | `VisitsTab.vue:281-295` relation/drag seed |
| N10 | DELETE `/visits/{visit_id}/forms/{form_id:int}` | `visits.py:381` | `VisitsTab.vue:269,320` single-visit remove/matrix uncheck |
| N11 | POST `/projects/{project_id}/codelists/{cl_id}/copy` | `backend/src/routers/codelists.py:119` | CodelistsTab source row |
| N12 | PUT `/projects/{project_id}/codelists/{cl_id}` | `codelists.py:156` | CodelistsTab opened editor |
| N13 | PUT `/projects/{project_id}/codelists/{cl_id}/snapshot` | `codelists.py:190` | `CodelistQuickEditDialog.vue:320`, FieldsTab/FormDesignerTab parent seeds |
| N14 | DELETE `/projects/{project_id}/codelists/{cl_id}` | `codelists.py:257` | CodelistsTab row/confirmation |
| N15 | POST `/projects/{project_id}/codelists/batch-delete` | `codelists.py:274` | CodelistsTab frozen selection |
| N16 | POST `/projects/{project_id}/codelists/{cl_id}/options` | `codelists.py:318` | CodelistsTab selected existing dictionary |
| N17 | PUT `/projects/{project_id}/codelists/{cl_id}/options/{opt_id}` | `codelists.py:342` | CodelistsTab option editor |
| N18 | DELETE `/projects/{project_id}/codelists/{cl_id}/options/{opt_id}` | `codelists.py:374` | CodelistsTab option row |
| N19 | POST `/projects/{project_id}/codelists/{cl_id}/options/batch-delete` | `codelists.py:394` | CodelistsTab option selection |
| N20 | POST `/projects/{project_id}/codelists/{cl_id}/options/reorder` | `codelists.py:417` | CodelistsTab option drag/ordinal seed |
| N21 | POST `/projects/{project_id}/codelists/reorder` | `codelists.py:432` | CodelistsTab dictionary drag/ordinal seed |
| N22 | PUT `/units/{unit_id}` | `backend/src/routers/units.py:85` | `UnitsTab.vue:104` editor |
| N23 | DELETE `/units/{unit_id}` | `units.py:139` | `UnitsTab.vue:120` row |
| N24 | POST `/projects/{project_id}/units/batch-delete` | `units.py:161` | `UnitsTab.vue:149` frozen selection |
| N25 | POST `/projects/{project_id}/units/reorder` | `units.py:208` | `UnitsTab.vue:165-181` drag/ordinal seed |
| N26 | POST `/forms/{form_id}/copy` | `backend/src/routers/forms.py:252` | `FormDesignerTab.vue:832`; preserve F1 before/after metadata |

CodelistsTab detailed host anchors: `:50-51,77,224,238,260,274,290,300,322,346`. Visits loads: `VisitsTab.vue:91-94`; Units: `UnitsTab.vue:60`; designer dictionaries/units: `FormDesignerTab.vue:535,541`; FieldsTab already has paired snapshots at`:103-104`. Frontend source map is static evidence, not rendered acceptance.

## Explicit Exemptions / No New Scope

| Family | Reason / required regression |
| --- | --- |
| Fresh visit/codelist/unit create, including library quick-add | New content without an old target-child ID; retain existing F1 metadata/own-write proofs. Option-add is NOT exempt because it targets an existing dictionary. Existing nineteen core creation gates remain strict. |
| Template and Word imports | Source-only additive forms and server-live dependency resolution, not old target updates. Template files remain read-only; Word upload ownership/expiry/cleanup remains unchanged. Any future overwrite/target-ID branch must be reclassified, not inherit this exemption. |
| Project DB import/merge/auto import | File input creates new projects/current server identities; do not load private online state or copy old incarnations. |
| Project create/full-project copy | New Project graph, no replacement of the restored Project row; source data read server-side. No claim about unrelated hard-purge/project-ID reuse. |
| Project list order/delete/batch-delete | C6 preserves the Project identity/list slot and does not restore these container operations. Preserve existing explicit owner/lifecycle semantics. |
| GETs, batch-references POSTs, Word/database export, Logo read, template search | Read/export actions do not overwrite an old design row; normal export is not archive creation. |
| Settings/org/auth/admin history controls and Agent credential/approval/tools | Different authority/protocol. Preserve existing gates and Agent fingerprints; C6 separately retires unapplied proposals and keeps exact applied replay. |

No blanket exemption for arbitrary future routes, imported target IDs, binding edits or an old dictionary/visit source. **The finite inventory covers projects, forms, fields, visits, codelists, units, import_template and import_docx routers, plus export's POST Word export as an explicit design-read exemption.** Exclude admin, design_baselines, agent_access, agent_tools, auth, settings, organization_presets and template_fields modules by their documented realm; the admin screenshot-cleanup route inside import_docx is still explicitly inventoried and exempted by realm. The test enumerates every backend/src/routers/*.py module except __init__ and requires it in exactly one of these two lists (currently9 in-domain+8 realm-excluded=17); an unlisted or doubly classified module fails, as does any unclassified in-domain mutation.

At dcccf4f the fixed declaration totals are **67=19 core+26 identity+22 exempt**: projects9/forms8/fields14/visits10/codelists13/units6/import_template2/import_docx4/export1. The additional seven exemptions are POST template preview/execute; Word preview/execute/screenshot-start/admin-cleanup; Word export. New declarations in this domain require classification; new project-design modules require explicit domain registration, not silent omission. Do not classify by HTTP verb alone.

Static declaration coverage is not proof of append-only semantics: an existing execute handler can change without a new route. Add behavioral regressions using a nonempty target graph to prove template/Word imports accept source selections only, preserve existing semantic content/bindings and resolve reused libraries from current server state; only explicitly documented append-order effects are allowed. New target-ID/overwrite behavior requires reclassification, affected tests and review even when its route string is unchanged.

## Protocol Decision / Necessary Deviations from Research Recommendations

Adopt option B: same header/tag/status codes, compare only project/incarnation for N01–N26; C6 replacement rotates a server-minted incarnation and advances the counter in its graph transaction. Ordinary edits keep incarnation, so same-incarnation older revisions remain valid on these management routes. Core nineteen remain complete-tag strict and their existing identity check blocks post-restore reviewed overwrite.

Reject option A (full revision checks everywhere): it would require broad ordinary conflict review/own-write chains in all management hosts, exceeding the minimal restore-safety goal. Reject a new header/restore-floor/auth-version logout scheme: it adds protocol/state or affects unrelated projects/Agent credentials.

**Preserve existing lifecycle compatibility.** Fable proposed universal404 on recycled management targets, but current §17 intentionally retains recycled-owner behavior on the three metadata routes, including form copy. The safety requirement does not require changing unrelated recycle behavior. Plan defaults to existing per-route authorization/lifecycle semantics before identity validation; core strict nineteen retain their current active-project rule. Any implementation finding that truly requires a lifecycle change must be reviewed explicitly rather than added by generic middleware.

**Profile ownership:** generic DesignRoute scope must not acquire a second writer connection alongside get_plain_session/service-owned commit. Use one authoritative profile Session, authentication/resource/identity checks and mutation on that same physical transaction. Preparation may occur outside it, but re-read project/current Logo under the writer lock; never commit or clean files from a stale preflight ORM object. Rejected writes retain old files/bindings; newly prepared unbound data is compensated, with cleanup failure reported rather than falsely claiming file-level atomicity.

**Race wording:** a rotation primitive alone need not reject a prior ordinary edit. The C6 caller rechecks its reviewed complete revision/current hash before rotation. Tests distinguish rotation-first→old management refusal from management-first→C6 stale review or a newly reviewed valid replacement.

## Required Validation, Not Yet Run

Backend: fixed26-set plus finite complete route classification; missing/invalid/foreign/rotated identity refusal, ordinary old revision acceptance; same-/cross-project reused child IDs; profile upload/preset/clear/commit/compensation/one-connection behavior; three new coherent GETs; rotation/no-op/rollback/C2 admission; real two-connection races; all exemption regressions and preserved lifecycle/error precedence. No automatic current-tag fetching in protocol tests.

Frontend: exact seed-response tag; stale editor after409 plus fresh parent reload still sends old tag; frozen cards/selection/drag; mixed-incarnation visit+form rejects locally; metadata draft from one detail response; quick-edit edit versus create; whole-form copy If-Match and F1 chain; core TARGET_CHANGED/input/history semantics; auth/context/deactivation/generation/no-retry behavior. Missing tags cause local refusal rather than a mutation.

Existing test paths and commands are in `implement.md`; new dedicated suites remain future RED-first deliverables. Real browser launch/temporary credentials and an external one-shot rotation harness require separate disposable-scope approval. Full restore→old page acceptance belongs to C6; this prerequisite does not implement a recovery endpoint, test-only tick/rotation route or production operation.
