# C7-D round10 D2-only progress

Status: scoped local GREEN, provisional; NOT independent T or final acceptance. Writer quiescent after handback.
Authority: round10 brief; exactly two source/test paths, no renewed broad D scope or automatic round11.
HEAD: f96a75ad1f7ee6506177b4713e69f9380cc9f090; branch task/system-full-backups; no Git mutation.
Evidence: /tmp/c7-round10-D-4qd969bn (scripts, original exits/logs, diffs, before/after hash snapshots retained).

## Changes
- backend/src/services/system_backup_retention.py: shared confirmed-path no-safe-point refusal before tombstone/unlink; in-memory corrupt/unknown candidate protection; bounded warning propagation across preview/result/automatic outcome; own durable last-good pin plus reader lease through removal.
- backend/tests/test_system_backup_retention.py: 38 new parametrized cases covering A/B/C, before/after review faults, all-unusable/empty/unknown precedence, binding guards, own/foreign pins, removal leases and positive manual/scheduled paths.
- Owned fixture permits catalog-unusable seeds; unexpected-member test now requires earlier verified-review exclusion, integrity warning, unchanged catalog and zero removals instead of a later destructive-phase exception.

## Verification
- RED initial original1: 25 failed/9 passed/19 deselected; included missing explicit page argument in new tests (red.log).
- RED confirmed before source edits original1: 25 behavioral failures/9 passed/19 deselected (red-confirm.log), after owned test page argument correction.
- Agreed GREEN original0: retention/API/jobs/file-mutations suites 101 passed/38 warnings/15.26s (green.log).
- Ruff F original0; Ruff format check original0, two files already formatted; own actual production/test diffs reviewed.
- Exact two-file hashes/mapping SHA256 and porcelain-status SHA256: before.json / after.json in evidence root; initial mapping 66529ded4a218c0dce42b034ffdc5adfedcbbbed3540414cc0662c47968b563f.

## Limits / next gate
No unowned source/test changes, HTTP/schema/dependency changes, real backup/restore/services/credentials, helpers/agy, or main-probe execution.
Full suite/build/coverage, browser/native/restore/power-cut/production acceptance and fresh T/final security audits NOT RUN; >=80% and no-decrease unmeasured.
Next: main verifies scope/hashes, reruns its immutable 7+3 probes and affected regressions, then decides acceptance; no worker blocker found.

# Round12 consolidated A/C/D repair (Fable writer, 2026-12-15)

Status: scoped local GREEN; writer quiescent after handback; NOT independent T/final acceptance/model-identity proof.
Authority: research/redo-round12-fable-brief.md; exact6 paths; HEAD f96a75ad1f7ee6506177b4713e69f9380cc9f090; no Git mutation.
Evidence: /tmp/c7-round12-Fable-LZSAQe (run.sh proxy scrub, RED/GREEN logs, basetemps).

## Changes
- system_backup_storage.py: backend/src and agent_bridge added to the existing symmetric `_overlaps` exclusion (equal/descendant/ancestor refuse); static trusted-walk checks unchanged.
- system_backup_service.py: in `_seal`, before manifest write/publication: final entries+manifest <= limits.max_files; private `_check_record_count(count, *, limit=100000)` over all sidecar descriptors; exact `to_bytes()` length <= limits.max_manifest_bytes (all 507 STORAGE_FULL). Write sinks unchanged in `_seal`.
- system_backups.py: body/query overflow 413 SYSTEM_BACKUP_REQUEST_LIMIT; fullmatch lowerhex32 selectors / lowerhex64 result_hash; shared compare/report form_id/category parsing; closed exact 8-pair SnapshotError table with fixed details, others generic 500.
- Tests: synthetic `storage.__file__` repo A cases; real zero-active/seeded engine C cases with equality/+1, prior-point preservation, call-through spy; real TestClient D cases incl. external renderer boundary patch only.

## Verification
- RED before source edits: A exit1 5 failed/6 passed (red-A.log); C exit1 5 failed (2 DID NOT RAISE, 3 missing validator) (red-C.log); D exit1 39 failed/36 passed after one own positive-fixture correction (red-D2.log; first red-D.log 40 failed).
- Own test-arithmetic correction (not a production repair): seeded record case has 5 records (2 captured incl. recycled + 3 generated), first expectation 3 was wrong (green-C.log).
- Agreed ten-suite pytest original0: 312 passed/151 warnings/173.37s (agreed-green.log); after owned ruff-format of test_system_backup_api.py, rerun original0: 312 passed/151 warnings/171.29s (agreed-green-final.log).
- Ruff F original0 (both runs); format --check original1 first (api test only) -> owned reformat -> original0, 6 already formatted.

## Limits / next gate
No seventh path, helpers/agy, main-probe execution, real data/services, dependency/Git mutation. Full suite/coverage/build, browser/native, production-scale (100001 records/16MiB manifest) NOT RUN. Main verifies delta/security, reruns held probes, then F docs/freeze/fresh T/final audits.
