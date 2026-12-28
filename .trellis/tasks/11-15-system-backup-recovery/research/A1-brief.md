# Slice A1 Dispatch Brief — Baselines Accepted

CURRENT: main accepted BOTH immediate pre-C8 baselines before dispatch: backend4938pass/32skip,total20032/21441/src19847/21222; frontend full/npmcoverage exit0,87imported files exact counters in `baseline-results.md`.624source-map/HEAD unchanged. A1 is authorized under the formal implementation/test approvals; main's Agent dispatch owns actual launch and handle (not inferred from this document). Source/head `e32c466`; execution root `/home/decade/crf-editor-c8-exec`. Current authority/board: `research/execution-state.md`. Implementation model requested Sonnet; actual identity only if exposed. No helper agents, commit, install/full suite/build/clean or live/external data operations.

## Exact A1 Exclusive Write Scope

New backend files:
- `src/services/system_recovery_types.py`
- `src/services/system_recovery_errors.py`
- `src/services/system_recovery_control.py`
- `src/services/system_recovery_generation.py`
- `tests/test_system_recovery_control.py`
- `tests/test_system_recovery_generation.py`
- `tests/recovery_control_helpers.py` only if a genuinely shared fixture is needed.

Existing product file: `backend/src/services/system_backup_control.py` ONLY (A owns the control changes). Own task report only: `research/progress-A1.md` and a concise `research/A-contract.md` interface handoff. All other task/parent/spec files belong to main. Do NOT edit main.py/database/jobs/conftest/auth/Agent/renderer/backup storage/service/admin/retention/worker/scheduler/UI/DTO/manifest/pairs/lockfiles. Those A-owned C7 adapters wait for a later SAME-owner A2 after B/D interfaces return. Report an unowned prerequisite; never patch a sibling.

## Read Before Coding

Current authority override → PRD/design/implementation → `research/activation-safety-contract.md`, `c7-handoff-update.md` → relevant root/backend CLAUDE and prefs. Read exact ORIGINAL auth/security, external control/database and cross-stack §§3/16/17/18/20 ranges needed; injected prefixes are incomplete. Use source-only current C7 ControlStore/storage/pins/owner/init patterns, schema/provenance and their targeted tests. Never read real config.yaml/.env/DB/uploads/credentials. Reuse existing APIs/patterns; use Context7 for any genuinely new third-party API, no new dependency.

## A1 Contract / TDD Acceptance

1. RED first using synthetic temp AppConfig roots and real external SQLite/files. Preserve current C7 owner/pin/catalog/policy and v1 schema/manifest/provenance; no business DB migration, no whole-system restore/Word generation or startup wiring in A1.
2. Closed finite types/error codes safe for later routes, no raw paths/secrets in public projections. Recovery IDs/reviews/request digest/phase/outcomes/actor+verified generation, fixed activation-plan descriptor, bounds and typed data only. Keep it minimal, no general arbitrary-SQL/path/admin bypass API.
3. C8 state in SAME `control.sqlite3` as full/restore owner and pins; acceptance request+owner+source pin must be ONE physical SQLite transaction and exactly-once. Test concurrent controls, mismatched replay, failure at each write/commit and no phantom owner/pin. Preserve C7 methods' old behavior until intentional A2 adaptations.
4. External DB-parent anchor records immutable installation/control UUIDs plus monotonic fence counter, NEVER mutable control-file hash. Trusted regular/single-link/non-overlapping private path, bounded canonical file parse/write/fsync. Inspect anchors/artifact predicate BEFORE a legacy C7 initialize/_ensure can recreate missing control. No main DB get_engine/open/bootstrap on this path.
5. First init only unambiguous both-absent/noC8tables/noowned artifacts; partial init, missing previously installed anchor/control, stale/mismatched counter or leftover stage/old/protection refuses. Bound parent scans and fail on unknown/overflow. Same-UID/root/whole-machine snapshot rollback protection is outside the approved boundary; do not claim hardware monotonicity.
6. Durable prepare-next-epoch → fsynced marker → active-epoch commit with exact matching prepared identity. Crash after any substep resolves only that proven prepare or blocked; counter never decreases. Verified in-memory generation cache under lifecycle lock; missing/uninitialized/lost state never silently becomes current auth. Provider interface needed by B/D, no changing token issuer yet.
7. Reviews expire10min, bounded32global/oneperactor/100-row sweep; target-admin proof metadata only, never password/hash/token persistence. Hashed confirmation token, owned source pin transfer and safe preview-cancel expiry. Persist bounded proof-failure counters (5actor/20installation per15min) across boots. Stub no false target password proof: actual proof belongs D.
8. Durable journal intents and fixed activation-plan digest descriptors; at most2cross-boot rollback attempts, maxoneperprocess, explicit pending-restart/terminal blocked states. No destructive worker/switch implementation; expose closed transitions for C/B, record expected versus actual immutable identities.
9. At most4retained generation/protection pairs, count incomplete/active; no automatic cleanup/reclamation. No status bearer/unauthenticated details; current-admin safe outcome APIs/interfaces, coarse maintenance status only. Artifact bytes/path/protection implementation belongs C.
10. Targeted RED→GREEN with real file-backed control, fsync/commit/tamper/fault cases and exact no-change assertions; mock external I/O only where necessary, not the core under test. Unit/integration markers and behavior names. Tests stay hermetic under existing conftest, do not auto-configure global budgets or adjust collection/timeouts/coverage.

## Integration Handoff

Return concrete functions/types/schema lifecycle ownership expected by B (bootstrap/tickets/blocked init), C (source/protection/journal/fixed plans) and D (generation/readiness/proof rate gate). Do not start those files or add placeholders that appear to authorize actions. Main owns adoption and may request an in-scope correction under the shared max2repair rounds/global two-failure stop. If a targeted repair fails twice, report evidence and STOP, do not launch helpers/agy or reset counts.

Compact return: exact paths/line summary, original RED command+exit and failure behavior, targeted GREEN command+exit/counts, isolation/source HEAD, interface handoff, omissions, worker quiescence. Slice-local green is not full coverage/security/production acceptance. Main inspects actual diff and unchanged predecessor map before accepting A1 or starting B.
