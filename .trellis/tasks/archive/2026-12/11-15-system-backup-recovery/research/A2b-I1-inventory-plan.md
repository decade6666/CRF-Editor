# A2b-I1 — Additive Bounded Artifact Inventory

## Authorized goal and decision (2026-12-19)

ORIGINAL A ownership work after C1, within approved C8 execution. Main accepts the fresh local source-review recommendation to split inventory I1 from later pure projection I2. I1 scans only; I2's historical incomplete-state policies are deferred, not resolved by this file. No B/legacy inspection/readiness/source-selection adoption. New helper module isolates bounded directory observation while generation.py (771 lines) stays byte-identical; this is an additive helper, not a runtime/architecture rewrite.

Local requested-Fable review aba30c8c7037950c7 supplied source findings/design advice, NOT human approval or verified executing identity. It violated its no-command/dedicated-Read instructions by using read-only Bash grep/sed/ls; no tool was reported denied and no writes/delegation occurred. Record the deviation, not clean compliance. Main independently Read actual generation naming/path helpers, existing trusted walk and DTOs/helpers. Agy consultation NOT RUN because authorized non-project/session-denial parameters were not reliably recovered; no guessed session/settings/private transfer. Fable is the approved local fallback.

## Exact THREE write paths / sole Sonnet

1. `backend/src/services/system_recovery_types.py`: append ONLY the three frozen DTOs below. All pre-existing text/AST/classes/constants/functions unchanged; no projection DTOs/helpers yet.
2. NEW `backend/src/services/system_recovery_artifact_inventory.py`: public scanner plus private observation/group/digest helpers only.
3. NEW `backend/tests/test_system_recovery_artifact_inventory.py`: focused synthetic unit/integration tests only.

Both new paths must be absent at freeze. No edits to generation/control/C/C7/B/D/main/tests/helpers/frontend/settings/config/deps/CI/runners. No public re-export from generation (would be unnecessary caller change). Main owns task/contract/log records. No second writer.

## Exact DTOs (all `@dataclass(frozen=True)`)

```python
class RecoveryArtifactEntry:
    role: str             # database|logos|organization_logos|history_objects|marker_temp
    kind: str | None      # stage|old|protection; None only marker_temp
    token: str            # parsed32 lower-hex
    companion: str | None # -wal|-shm|-journal only database; otherwise None
    newline_alias: bool
    file_type: str        # regular|directory|symlink|other, no-follow stat
    nlink: int
    device: int
    inode: int
    service_owned: bool   # observed st_uid == os.geteuid(), NOT an admission decision

class RecoveryArtifactScope:
    roles: tuple[str, ...] # sorted roles sharing one lexical abspath parent
    status: str            # complete|absent|unsafe|error|overflow|aliased
    device: int | None     # opened parent identity, else None
    inode: int | None

class RecoveryArtifactInventory:
    status: str            # complete|incomplete|path_overlap|unsupported
    scopes: tuple[RecoveryArtifactScope, ...]
    entries: tuple[RecoveryArtifactEntry, ...]
    unknown_reserved_count: int
    digest: str            # deterministic SHA256
```

No paths/raw names/base names/raw exceptions/UID values in these DTOs or safe outputs. Entry stat identity is structural only; content/size/mtime/descendants are not attested. No ready/drained/selectable/ownership fields. `len(entries)` is an observed recognized-name count, NOT a replacement for legacy TOTAL under unsafe/error/overflow conditions.

## Public API and dependencies

`inventory_recovery_artifacts(config: AppConfig) -> RecoveryArtifactInventory`

Reuse `system_recovery_generation._absolute_path`, `_paths_overlap`, `_artifact_name_pattern`, `_MARKER_TEMP_RE`, MARKER_NAME/MARKER_TEMP_PREFIX. Reuse `system_backup_storage._walk_trusted(parent, create=False)` **as a context manager** yielding the owned directory fd (actual source68–110); it closes its own fd, never manually double-close it. No imports from C recovery storage/protection/bootstrap/maintenance; generation must not import the new module. Import PARENT_SCAN_LIMIT into the new module so isolated tests can monkeypatch it. Existing typed SystemBackupError may be caught for safe scope refusal; no new error enum.

Context7 Python resolve failed fetch/no external docs verified. Main installed Python3.10.21 doc/capability probe confirmed scandir(fd), fd-relative no-follow stat and caller fd still valid after iterator closes. Reviewer claims about CPython duplication/rewind were NOT documented/verified and are not a relied-on contract. Each scan opens a fresh trusted fd; iterator and walk context own their respective lifetimes.

## Exact scan semantics

1. `_paths_overlap(config)` -> status path_overlap, empty scopes/entries/count0, deterministic digest, no filesystem writes. Capabilities missing (O_DIRECTORY/O_NOFOLLOW, scandir fd, stat dir_fd/nofollow) -> unsupported; no weakened fallback.
2. Group lexical absolute parent Paths exactly like legacy: DB parent/database + marker_temp roles, upload parent/logos+organization_logos, history parent/history_objects. Same Path scanned once. Sort groups/results by logical role tuples, not absolute path. Different opened groups with identical device/inode are BOTH aliased and contribute zero entries/count.
3. Parent lstat missing -> absent; other OSError -> error; symlink/non-directory -> unsafe. Open every ancestor no-follow through existing `_walk_trusted(create=False)`. Its SystemBackupError -> unsafe; other observation OSError -> error. Compare opened fstat dev/inode with initial lstat; mismatch -> unsafe. Root/path ownership validation is supplied by that existing walk, not a single O_NOFOLLOW flag on a multi-component path.
4. `with os.scandir(fd)` consumes at most LIMIT+1 names per distinct parent. On LIMIT+1 -> overflow; stop and discard ALL observations/unknown count for that scope. Never listdir or materialize unbounded names. Include irrelevant names in the iteration limit, as legacy does. No recursive walk, content opening, mkdir, file/control reads or repair.
5. Match in old order: exact marker on DB parent skipped; marker-temp regex on DB parent; per-base existing regex; otherwise substring `.crf-recovery-` increments separate unknown-reserved count. Non-DB marker/companion-on-nonDB-base are unknown-reserved, not recognized entries.
6. Avoid duplicating naming regex. Existing regex `.match` gives a matched canonical prefix; `match.end()!=len(name)` identifies the legacy one-final-newline alias. Parse matched prefix/token/companion using trusted fixed prefix lengths; mark alias separately. Marker temp similarly uses actual matched prefix. Identity `(role,kind,token,companion,newline_alias)` distinguishes canonical/alias without raw names or opaque hashing. Alias MUST NOT silently collapse into canonical ownership later. Unsupported/unsafe config has no parity promise.
7. Recognized child entries only: `os.stat(name, dir_fd=fd, follow_symlinks=False)`; record type/link/device/inode/service_owned. Symlinks/FIFOs/other/hardlinks are observed, NEVER opened/followed/filtered into a healthy object. Directories may legitimately have nlink>1. Any child stat failure makes entire scope error and discards prefix observations/counts.
8. Before accepting a scope, recheck parent path lstat and opened fstat identity against the original opened dev/inode; failure/mismatch is observable error/unsafe and discards observations. This detects sampled replacement, NOT an atomic FS snapshot or protection against external writers after the check. Future caller must provide exclusive lifetimes/root pinning.
9. Only complete scopes contribute entries/unknown count. Absent scopes contribute zero but remain explicit. Other statuses make overall incomplete; overall complete iff all scopes complete or absent. Sort entries by `(role,kind or '',token,companion or '',newline_alias)`.
10. Digest SHA256(canonical_bytes of version1/status/scopes/entries/unknown_reserved_count)); use actual exposed safe fields, no paths/raw names/exceptions. Deterministic across stable scans/input directory enumeration order. A changed inode/type/coverage/status must affect digest. Unknown-reserved names are count-only and always unresolved; digest does not identify their bytes/names.

## Horizon / nonclaims

Included: direct entries of grouped DB/upload/history parents. Marker observed only for exclusion/marker-temp matching, no marker parsing/control access. EXCLUDED: active root contents, descendants, all backup-root protection manifests/plans/receipts/random scratch. Scan completeness is only this horizon, not zero unknown bytes, metadata completeness, integrity, source eligibility, true drain or startup readiness. Existing `_scan_namespaces`, public artifact_count/TOTAL/state, providers, all B gates and current fail-closed runtime remain unchanged. I2 must later consume trusted complete metadata/pages and account for missing members/zero-entry rows; no lifecycle policy solved here.

## TDD and targeted worker verification

Use existing hermetic `/tmp/crf-a1-pytest.sh`, approved venv Python3.10.21, backend cwd, proxiesunset, jobsdisabled, no installs. No full C7/C6/build by worker. Evidence under `/tmp/crf-c8-exec-8J0sYD/A2b-I1-worker-*`, fresh never-overwritten paths/XML/log/original exit status; retain temp evidence. Authorized per-test throwaway fixture operations only; no shell cleanup/removal of retained/pre-existing artifacts.

Collect behavior tests before product implementation. Initial RED may show missing API/module; record exactly that limitation, not independent pre-product RED for every security branch. After GREEN cover: canonical four roles/kinds/DBcompanions, marker and marker-temp, both newline aliases, unknown names/nonDB companions, merged DB/upload/history parents, ordinary directory links vs hardlink/symlink/FIFO observation, missing/unsafe/error parents, limit exact/+1 and no positive prefix, nofollow ancestor, unsupported capability, entry-stat/iteration/open/fstat/post-scan parent race, aliased physical scopes, descriptor closure success/error/overflow, digest ordering/change, and zero writes/path leakage. Use real synthetic directories + existing make_config/snapshot helpers READONLY. Mock only external OS faults, not scanner under test. Capability-check mocks must not accidentally bypass the intended failing operation.

Run new file + existing generation/control/protection-adoption/switch-adoption affected tests, scoped ruff format/F over THREEpaths, and scoped types/new-module coverage. Old tests/helpers unchanged. Types100% immediate floor; new module>=80% minimum, aim full security-branch coverage and report actual missing lines. Do not compare a narrow worker run against broad module ratios or claim unmeasured critical-path100%.

## Main freeze and acceptance

Fresh baseline actual0:536PASS/275.758s/no fail/error/skip, all649inputs/SIX C/SIX oracles/head/product status unchanged; two new paths absent. Eight-module floors: generation370/452, control1339/1518, service1633/1996, protection468/537, verify373/460, storage549/655, types289/289, errors54/56; zero exclusions. Same-source recovery rerun is current post-binding test version; C7/C6 still earlier C1 versions. Evidence `A2b-inventory-baseline-{before,after,result,coverage}.json`.

Main freezes one existing-types preimage/all product hashes/oracles/new-path absence before sole Sonnet, audits exact append-only old text/AST and nonowned hashes/dirty scope after handback, independently probes nofollow/overflow/alias/no-write/lifecycle cases, and runs full recovery+C7+C6 with nine-module coverage (eight old per-module ratios must hold; new module>=80%, no exclusions). Fresh actual-diff/source/security review before acceptance. Global93.4284781493% backend baseline and frontend floors remain mandatory F, not replaced by scoped scores. No observer-module/user-facing integration/browser acceptance claimed.

STOP on ANY denied/blocked tool or unexpected prerequisite, no retry/rewrite/helper/delegation/model/provider/settings workaround. Only main dispatches, stable two-failure checkpoint/cumulative history retained. No live config/data/accounts/services/8888/systemd/deploy/Git/task archival/worktree/branch removal/retained deletion/cleanup/dependency/settings/CI/private upload. New helper availability does not authorize its adoption elsewhere.
