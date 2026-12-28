# I2 Source Proposal — Main Reconciliation Notes (NOT implementation-ready)

2026-12-19. Local fallback planner acb911ce9fd5b4c13 returned recommendations/no commands/writes/denials. No I2 writer or code authority. I1 is now accepted through actual R1 main609/623/463+25/quality0/scoped ratios/source hashes; this does not accept I2. Original A2b ownership policy is in A2b-retained-plan.md22–45: independent control facts, observed bounded ownership, not content/readiness/selectability, all unknown-name/type/collision cases conservative, no B changes.

## Useful proposal retained

Three-file pure stage: append immutable metadata/fence/projection DTOs, NEW pure projection module, NEW tests. Success-only `FenceObservation(request_id, evidence_or_None)` distinguishes confirmed pre-fence None from an omitted/error lookup. Pages preserve total/limit/items; every pair must remain represented even with no registry/FS entries. Partition only observed recognized entries; projection digest binds actual safe input structures/results, not a claimed I1 self-hash alone. Strict primitive/type validation before indexing/sorting/encoding; fixed existing invalid-input error, semantic contradictions unresolved/unknown. No config/OS/SQLite/control/provider imports or constructors in function module. No callers/source/B/readiness/cleanup privilege.

## Main factual closures (actual Source Reads)

- errors.py1–80 imports only future annotations, constants and safe exception/helper definitions; use existing invalid_input()/SystemRecoveryError INVALID_INPUT400, no new exception hierarchy.
- control.py131 `_MAX_FENCE_COUNTER=9223372036854775806`; artifact pre_counter must be strictly smaller (575–576), not any int64 counter.
- control.py227–228 PRE_ONLY phases include accepted/admission_closed/quiescent/protection_verified/staged_verified AND aborted_before_switch; successful public None remains confirmed pre-fence only. No terminal labels from I2 input alone.
- control.py530–543: INCOMPLETE pair REQUIRES protection_id,old_generation_id,activated_at ALL None. ACTIVE requires32hex protection/old-generation IDs and valid timestamp. Proposal permitting nonNone matching protection_id on incomplete pair is inconsistent with decoder.
- service.py2806–2814: active pair's protection_id matches artifact and old_generation_id MUST equal own fence.pre_generation[:32]. Proposal omitted the latter binding.
- control.py546–638: intent verified-only fields ALL None; verified requires64hex manifest hash, valid metrics/verified timestamp. Metrics511–527:0<DB<=MAX_DB_BYTES,0<=files<=MAX_FILES,DB<=total<=MAX_SET_BYTES,0<stored-total<=MAX_MANIFEST_BYTES; zero files means total==DB. Decide minimal faithful pure checks without importing control; do not silently accept impossible intent/verified shapes.
- I1 groups at most THREE lexical parents (DB,upload,history), each scans at most PARENT_SCAN_LIMIT accepted names. Valid combined entries can be3*10000=30000, not10000. Logical roles are four RESOURCE_KINDS plus marker_temp; kinds stage/old/protection (marker_temp None), file types regular/directory/symlink/other, status vocabulary source-documented. I1 has no shared role/status constants for the proposed binding test to import. Reuse RESOURCE_KINDS; validate interoperability against actual I1 output, not invented exports.
- I1 scope absent is an explicit observed missing parent; no role can physically exist below it. Distinguish that known absence from error/unsafe/overflow/aliased/missing scope (unobserved), not blanket absent=unobserved.

## Policy consistency still to settle

1. Partial/inconsistent pages: proposed observed positive labels might hide an unseen colliding row. Compare conservative all-unknown-until-complete vs positive-observed-only with explicit partial flag; prefer conscious fail-closed first-stage contract, never generic coverage==readiness.
2. Damaged VERIFIED+ACTIVE root sets: proposal downgrades to owned_incomplete, while initial policy framed that category around known incomplete reservations/preactivation ownership. Decide conservative unknown vs broader known ownership with explicit pair/member state; do not silently grant resume/cleanup or encode B policy. Metadata-only labels never prove integrity.
3. Enumerate ALL conflict axes: repeated protection_id/request_id/pair_id, repeated pair_id/request_id, duplicate fence observations, and different ACTIVE pairs claiming same protection_id. No good duplicate wins. Unknown row/pair occupancy must survive even0FS entries.
4. Decide per-entry device consistency with its covering complete scope (different namespaces may legitimately have different devices) and same-device/inode collisions. Do not apply file nlink1 to directories.
5. Snapshot/row semantic validation and pure digest must be mutually consistent, bounded and path-safe, not arbitrary asdict(JSON-unsupported objects). Do not introduce a generic reflective framework beyond necessary exact DTO primitives.
6. At least a real synthetic I1 inventory interoperability test is useful; a real public-control INTENT + successful None + zero-FS entry case can use existing helpers, without changing old helpers or shipping an adapter. A completed full restore is not needed merely to test pure algorithm, and no unit DTO fixture is claimed durable authority.

No unresolved item here requires provider/settings/Git/live/private-transfer permission; these are source/contract choices within original pure A scope. They still need closure before implementation. No new tables/path journals/offline repair/new dependencies or test weakening.
