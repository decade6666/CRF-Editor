# C7E — Global Administrator Backup UI

## Goal / Authority

Provide the project-independent admin backup UI against a frozen API spec. Parent R3/R4/R5/R7, AC3/4/6/7/8. Full-tier independent slice in the same C7 relay; final multi-task dispatch approval pending.

## Requirements

- Ready with approved HTTP contract; do not inspect/rely on in-flight backend outputs. Test mocks are contract fixtures only, never production fallbacks.
- Exact E paths in parent restart §E: panel/composable/DesignBaselinesView host, useApi additive backup-only streaming method and four own source/mount tests. Existing JSON/original64MiB methods stay unchanged; no App/package/global setup changes. Supported user-chosen writable sink streams large ZIP; unsupported browser shows unavailable, no Blob/token-URL fallback. Real picker/browser deferred C5.
- All requests via useApi/subpath-safe blobs. Current auth/activation/KeepAlive lifecycle gates polling and all pending results; deactivate/role-loss/A→B→A cannot install sensitive stale state.
- Manual confirmation/exact request outcome lookup, no auto retry after5xx/transport loss; schedules/clock hold/progress/completeness/bytes/residual protections and generation-bound policy/delete/cleanup confirmations truthful.
- Browse selected sealed set/projects/records, original download/comparison/report/full transport; no live-project dependency or C8 restore controls. Normal text/keyboard/a11y and Chinese user content.

## Acceptance

1. RED real component mounts cover complete/no-data/unavailable/busy/error/unknown/malformed contract responses, auth and lifetime transitions, active-only polling.
2. Wire methods/routes/keys match frozen JSON; no hidden retry/fake success, no incomplete pair downloads, NULL/unknown space not represented as measured0.
3. Confirm dialogs bind original selection/generation; current state reread after unknown mutation; C6 host behavior retained.
4. Own source/mount tests + existing frontend suite/lint/build pass; no lockfile/new dependency/global formatter. Legacy labels/OIDs/free text remain case-preserving display, no stored transformation. Browser evidence NOT RUN/deferred C5, not implied by mounts.

## Scope / Resources

Independent of A/B/C/D code; main prepares npm ci once, E exclusively owns frontend test/build outputs until quiescence. Own `/tmp/c7-redo-E-*/` logs, no shared coverage. Task write only `relay-progress-E.md`. F later checks actual returned backend/frontend coherence, not just fixtures. No production/credential/browser/Git actions.
