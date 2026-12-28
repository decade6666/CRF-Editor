# B-S2b P2 — Unused Read-Only Abort Receipt Observer

## Authority / exact scope

Formal human answer **继续 C8 剩余阶段** reauthorizes original C8 from P2, overriding the previous post-comment STOP; no Git/live/data/service/config/settings/dependency/cleanup permission, no failure-count reset. P1 M1/M2 repair + separately authorized three-comment followup verified in bounded scope (`B-S2b-P1-noqa-main-gate.md`), not whole C8. Source freeze `B-S2b-P2-main-source-before.json`: maintenance c52d63e2…, tests da59607c…,657sources/6C/22mainoracles/HEAD/status stable.

ONE requested-Sonnet writer EXACT TWO existing paths:
1. `backend/src/services/system_maintenance.py`: APPEND new private `_audit_receipt_*` helpers, `_audit_ReceiptObservation` DTO and `_audit_observe_abort_receipt` at EOF only. Existing bytes must remain IDENTICAL PREFIX; NO new module-level imports.
2. `backend/tests/test_system_recovery_lifecycle_audited_reopen.py`: APPEND tests at EOF only; old bytes IDENTICAL PREFIX, use function-local imports/fixtures as needed. No reformat of original bytes/imports/helper nodes.

No existing proof/controller/capture/reopen/dispatch/S2a helper/DTO/constant/export/test edits, no new product module/public API/caller/schema. UNUSED observer only, no serving behavior. Main owns records/oracles/acceptance. Tool denial/block=>STOP no retry/rewrite/reroute/helper/provider/settings workaround. No recursive agents, Git writes, real config/data/receipts/services, network/install or cleanup. Scratch only task-scoped /tmp directory.

## Source-reviewed choices

Read-only Fable planner af33ad55 checked narrow helper/producer/type ranges, no runs/writes. Main checked producer format/keys/schema, accepts algorithm with clarifications below. Agy NOT RUN (prior privacy-safe invocation unavailable); aliases not identity proof. Review advice grants no permission. Current precise write plan gets fresh review before source writer.

- Reuse unchanged `_baseline_open_chain`, `_baseline_stat_dict`, `_baseline_FILE_FLAGS`, `_baseline_CHUNK_BYTES`, `_baseline_CAPABILITIES`, `_baseline_MAX_PATH_BYTES`, `_baseline_MAX_DEPTH`, `_baseline_hashlib`, `_baseline_stat`, `_baseline_Path`, `_baseline_Refusal`, `_audit_require`. Dependencies ONLY function-local imports; no TYPE_CHECKING/new exclusions/eager service edges.
- Accept only trusted EXISTING backup root; missing receipt below it can be genuine absence, missing backup root is refusal. No creating `sidecar_directory`, `_receipt_path` default, `_readonly_sidecar_dir`, service instance, publisher or read-authority API.
- Read capped by initially observed size; NO EOF read/probe (including zero); post-read fstat+named checks detect persistent growth. No SQLite/control transaction, receipt publication or mutation.
- Tests use fault injection for PermissionError across accounts, never privilege-conditioned skips. Track live descriptor acquisitions and assert outside generic catch, not just fd-count/cumulative sets.

## Exact DTO / signature (all append-only private)

```python
@dataclass(frozen=True)
class _audit_ReceiptObservation:
    chain: tuple[tuple[int, int], ...]
    missing: str | None
    missing_parent: tuple[int, int] | None
    directory_meta: tuple[tuple[str, int], ...] | None
    leaf_meta: tuple[tuple[str, int], ...] | None
    receipt_sha256: str | None


def _audit_observe_abort_receipt(
    *, paths: Any, owner_id: str, snapshot: Any, artifact: Any, deadline: float | None
) -> _audit_ReceiptObservation:
    ...
```

Return no payload, absolute path or authority/phase. `chain` is ordered (dev,ino) pairs derived from validated final-pass prefixes (strip names from `_baseline_Chain.prefixes` on return; compare full triples internally). `missing` is exactly recovery, receipts, validated-owner-aborted filename, or None; missing_parent identity records true ENOENT edge. Fixed directory/leaf stat dicts become sorted tuples for immutability/equality. P3 can compare two full observations; no readiness/receipt-authority claim or new caller.

Optional cohesive private helpers `_audit_receipt_pass(root,leaf,guard,*,read)` and `_audit_receipt_validate(raw,owner_id,snapshot,artifact)`; all additional top-level names prefixed `_audit_receipt_`. No generic filesystem framework.

## Algorithm / exact refusals

Whole observer boundary catches meaningful observation/parse/input exceptions with `MaintenanceStateError('abort receipt observation is unprovable')` chained from cause. No payload/path/detail leak/logging, partial return, swallowed cleanup failure, BaseException catch or error-as-absence. Docstring: point-in-time observation under caller lifecycle ownership, not atomic/ABA proof or serving authority. All fds/iterators close before final guard/return; close errors refuse, no failed-close retry.

### 1. Inputs / one deadline budget BEFORE filesystem work

Local import `_LexicalPaths`, `GenerationSnapshot`, `ProtectionArtifact`, `is_hex_id`, limits/phase_guard. Require exact concrete types for paths/snapshot/artifact. Require all `_baseline_CAPABILITIES` true. Root = paths.system_backup_root: exact str/absolute/canonical lexical (`str(Path(root))==root` AND `os.path.normpath(root)==root`), anchor `/` only (reject `//` aliases), no dot/dotdot components, >=2parts. Enforce existing private MAX_DEPTH and MAX_PATH_BYTES on the COMPLETE root/recovery/receipts/<owner>-aborted.json path (count all components/separators and filesystem-encoded bytes), not just root. Do not abspath/resolve/follow/normalize a supplied alias. Local input shape is not permission to use arbitrary user paths; P3 must pass original proof paths.

owner_id exactstr/lowercasehex32; snapshot generation exactstr/lowercasehex64; artifact request_id==owner, protection_id exactstr/lowercasehex32, state intent with manifestNone OR verified with exactstr/lowercasehex64manifest. Exactstring types are required, not merely str subclasses accepted by is_hex_id. No retroactive ownership assertion beyond supplied DTO binding; P3 owns all installation/counter/pair/phase evidence. Leaf derived ONLY f'{owner_id}-aborted.json'. Before phase_guard, deadline must be None or exact int/float (notbool), finite via local math.isfinite; expired input refuses before any open. Use one `phase_guard('verify',overall_deadline=deadline)` and immediate check (cap300s/earlier caller deadline); checks around syscalls, reads, passes and closes. No fresh budget mid-observation/unjoined background work.

### 2. One pass (`read=True` first; `read=False` rewalk)

A. `_baseline_open_chain(Path(root),guard=guard,final_service_only=True,keep_parent=False)`: require target present (no missing ancestor/root accepted), service UID/0700 and pinned root identity/prefixes. Root observation validates trust, NOT filesystem mount attestation. Keep root binding stable while observing descendants; compare configured chain prefix and root inode through second walk and final pass. No root or recovery timestamps in returned observation (other legitimate control reads can touch parent metadata).

B. `_baseline_open_chain(Path(root)/'recovery'/'receipts',...,final_service_only=True,keep_parent=True)`. Full chain begins with exactly validated root prefixes. Require service-private recovery and receipts directories0700 when present; check recovery via opened parent fstat in present/receipts-missing cases. Only allowed missing cases:
- missing recovery: prefixes==root prefixes, missing_parent==root identity, trusted parent0700;
- missing receipts: prefixes==root prefixes + actual recovery identity, recovery parent euid0700;
- present directories then leaf ENOENT, below.
Any missing ancestor above root/other component, stat/open/permission error or changed prefix refuses, never absence. Validate actual opened/named directory identities (existing chain helper handles nofollow/trust); preserve helper unchanged.

C. Leaf nofollow named stat relative receipts fd. Only initial FileNotFoundError denotes absence; every other OSError refuses. Preflight BEFORE open: regular, serviceeuid,0600,nlink1, dev==receipts directorydev, size1..MAX_RECEIPT_BYTES. Links/FIFO/socket/dir/device/foreigndev/unsafe ownership refused before open.

Open fd-relative with `_baseline_FILE_FLAGS` (nofollow+nonblock); later ENOENT/open error refuses. fstat equals named metadata. If read=True, bounded <=1MiB chunks with remaining=initialsize, early zero-read/truncation refuses; never request beyond remaining/EOFprobe. Partial POSITIVE os.read results are consumed and looped safely; only early zero bytes before remaining reaches0 constitutes truncation refusal. No request ever exceeds remaining; on read=False still open and fstat/named-check without reading contents. Post fstat and nofollow named stat equal preflight; receiptsdir fstat equal original directory_meta (includingctime/mtime). Close leaf in finally, no retries. Return internal observation+local raw bytes (only firstpass), not outward payload. Directory absence/leafabsence also get repeated observation, never early unverified success.

### 3. Present document validation

Strict UTF8 decode; json.loads duplicate-key-rejecting object_pairs_hook (any nested duplicate refuses). Exact dict and exact key set locally imported `_RECEIPT_FIELDS`; canonical_bytes(document)==raw; immutable constants `_RECEIPT_FORMAT` imported locally, never service construction/method call.

If a document is PRESENT and artifact.state is intent, refuse as unprovable regardless of authority, even a synthetic null-manifest document. A real service abort first reads a manifest, so its nonnull hash cannot be corroborated by an intent row whose manifest is None; do not invent a producer-impossible intent-positive. Absence with an intent row remains valid. This is conservative enforcement of existing unprovable-binding refusal, not a permanent availability waiver or new readiness proof; present-intent manifest provenance remains a C8 completion item before claiming full abort support. For a present VERIFIED row require exactstr fields matching format/system-recovery-receipt-v1, outcome aborted_before_switch, direction pre_fence_abort, request_id owner, protection_id artifact, manifest_sha256 EXACT verifiedartifactmanifest, generation snapshotgeneration. binding_digest/plan_sha256/state_digest/rollback_attempt all isNone (0/False not accepted). Authority/phase only:
- authoritative + aborted_before_switch for verified;
- tentative + protection_verified for verified.
Intent plus any PRESENT receipt refuses before these success cases; there is no tentative/quiescent positive in this P2 observer.
No protection_started event name/pre_fence startup phase. created_at exactstr,ASCII, `_valid_timestamp`, ASCII fullmatch YYYY-MM-DDTHH:MM:SS[.1..6digits]Z, valid calendar; offset/naive/Unicode/digit/wrongtype/over64refuse. Startup generic receipts with no protection binding remain refused/outside in-process scope, not a producer change.

### 4. Rewalk / result

Second full pass read=False, compare chain/missing/missing_parent/directory_meta/leaf_meta to first, require exact equality. Exact outward shapes:
- recovery missing: chain=rootidentitypairs, missing='recovery', missing_parent=root(dev,ino), directory_meta=None,leaf_meta=None,sha=None.
- receipts missing: chain=root+recoveryidentitypairs, missing='receipts', missing_parent=recovery(dev,ino), directory_meta=None,leaf_meta=None,sha=None.
- leaf missing: chain=root+recovery+receiptsidentitypairs, missing=leafname, missing_parent=receipts(dev,ino), directory_meta=sortedreceiptsstat,leaf_meta=None,sha=None.
- present: samefullchain, missing=None,missing_parent=None,directory_meta=sortedreceiptsstat,leaf_meta=sortedleafstat,sha=rawSHA256.
Chain always ends at deepest validated directory. Keep root walk A handle OPEN around walk B and leaf validation (not just its identities). Check explicit0700 on rootmeta/receiptstargetmeta and fstatparent for recovery; unchanged chain helper by itself only rejects022, not non0700 modes. This detects observed drift, not maliciousABA. Final guard AFTER successful closes. Return frozen observation carrying SHA256(raw) if present elseNone. None means this observation found genuine absence, not unchecked error or timeless absence.

## Tests (append, TDD)

Within first4necessary toolcalls after narrow plan/preimage checks create real new tests and immediately run missing-helper RED (not a scratch simulation). Then write all P2 tests/run FULLnewmoduleRED BEFORE source additions. MissingAPI AttributeError/ImportError is valid initial RED; preserve original exit reliably (no tail pipeline without PIPESTATUS). Existing57tests must stayPASS while new P2matrixfails onlymissinghelper, not setup/TypeError. Only then implement append-only helper/GREEN. No skipped/xfail/sleep/newnoqa/exclusions/rewrittenoldtests.

Tests localimport/read existingmake/init/transition/publicgetartifact helpers, actual canonical fixture written only in synthetic tmp_path. Fixture may use real sidecar_directory/write_atomic_file explicitly as setup (NOT observer), or private tempdirs/files0600. Use real one artifact/publicregistration for corepositive, direct frozenDTO for faultmatrix. Milestones outside generic exception boundary, realread/traversal reached, unsafe-preflight proves no leafopen, no requiredpositivebehavior stubbed.

Cover present VERIFIED tentative/authoritative positives through actual registered+completed artifact, repeat equality/frozenexactDTO/digest/content+mtime unchanged; presentintent receipts both with realnonnullhash and syntheticnullhash MUSTrefuse, genuineintentabsence stillpasses; three genuine absences/no-create; missingroot/noncanonical/relative///alias/type/input mismatch beforefiles; all schemafixedfields/nullable/manifest/authorityphase/timestamps/canonicalwhitespace/order/dupkeys/list/UTF8/size; links/hardlinks/FIFO/special/dev/UID/modes/root/recovery/receipts0700; PermissionError fault (no accountskip), poststatopenENOENTrefuses; stat-open-replace, append/earlyzerotruncation/positivepartialreadaccepted/readextent, leaf/dirappear/disappear/swaps betweenpasses, NaN/infinite/booldeadline/expirybeforeopen/midread, close-after-releaseEIOallownedfdsclosed. Reject unexpectedearlyfailures by externalmilestone checks. No test imports from another test module; existinghelpers allowed. AST alloldbytesprefix, nocaller/newmoduleimports/writes/creates inobserver; no `/proc/fd`count-only leak proof.

## Main acceptance / budgets

Source freeze657sources/2preimages/HEAD/status/oracles, fresh main P2probesREDbeforehandoff; code/testoldbytesidenticalprefix+privateaddednodes+exactDTO/API+no caller/no write AST gate. Fresh readonly plan review beforewriter, actualchangedsource/securityreview and independenttesting afterreturn. Main target old282+newP2matrix and six repairoraclesPASS, ninefull-S2bintermediate unchanged expected1RED8PASS untilP3. Maintenance>=80%/no immediate1202/1268ratio decrease/<=66missing/no newly missing addedlogic/same4historicalexclusions; zero new configuredRuffdiagnostics relative16maintenance+3testbaseline (absoluteolddebt disclosed). Format/F/diff0. Full11module/C7/C6finalgate remainsP3, not waived; C8global/browser/native/production unclosed.

P2 is one bounded normal execute+verify, historical delivery/diagnosed/repair counts persist. Two substantive unresolved repair failures trigger existing independentdiagnosis; no selfdispatchedhelpers/reset. Explicit tool/safetyblock stops affectedaction, no alternateprovider/permissions. No P3 dispatch until main P2handoff accepted, but current renewed authority permits original remainingC8 once gates satisfied.

## Fresh exact-plan review and main resolution

Requested-Fable ab635876 GO-with-changes. Main applies R1 present-intent impossibility as conservative option(a) (no uncorroborated hash acceptance; no new long-term waiver), explicit0700 checks, normpath/no-dotdot/full-leaf path bounds, finite caller deadline, exact return-shape table, positive partial-read loop and exact two naming exceptions. A NaN caller deadline must be refused as malformed; existing phase_guard finite cap remains, so no false claim that the current capped guard was proven infinite. Naming exceptions `_audit_ReceiptObservation` and `_audit_observe_abort_receipt` are already allowed by main AST audit; other addednames `_audit_receipt_*`. Existing Ruff configuration is checked by actual command/delta16/3, not inferred from emptyconfig alone. No privilege skips/newnoqa. Scopealloldbytesprefix, no comparison againstHEAD's unavailableuntrackedC8source.
