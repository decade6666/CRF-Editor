# B-S1 — Anchor-Bound Audit Inspection (read-only, unused)

## Scope / authority

I1, I2/R1 and I3 are ACCEPTED as bounded, unused foundations. Human decisions 2026-12-20 (decision log): Q3 = in-memory drain baseline (DB identity + SHA-256 content, managed-file stat-inventory digest), in-process reopen only, startup stays blocked; Q4 = staged-then-aborted stays blocked as an accepted interim limitation AND a mandatory gate before C8 completion. S1 is the first B-audited-reopen prerequisite only. It enables NO reopen, drain, startup, source, cleanup, API or UI behavior; nothing calls the new function in product code.

ONE requested-Sonnet sole writer, EXACT THREE paths:
1. `backend/src/services/system_recovery_generation.py`
2. `backend/src/services/system_recovery_types.py` — append EXACT ONE state constant at the end of the module; old bytes are an identical prefix.
3. NEW `backend/tests/test_system_recovery_generation_audit.py`.

Everything else is read-only: existing tests/helpers (including `test_system_recovery_generation.py`), control/projection/inventory/maintenance/bootstrap/service/auth/C7/C6, schema, config, settings, deps, docs, task records. Main owns records, independent probes and the full gate. No Git/live/real-data/cleanup/install/build/external transfer. Tool denial/block => STOP; no retry/rewrite/helper/provider/model/settings workaround; no recursive helpers.

## Source facts (main-verified)

- `_inspect_anchors` (generation.py:420-546) is the only place producing the marker↔control binding (ids equal, counter relation, prepared tuple, active DB present). When `scan.artifact_count > 0 and not probe.active_request_pending` it returns `BLOCKED_ARTIFACTS` without a snapshot (493-500), discarding the binding.
- `inspect_installation` (549-569) runs path-overlap, namespace scan (path error/overflow/unknown reserved name), marker parse, then `_inspect_anchors`. Callers: bootstrap (4), maintenance (2), provider `inspect/load/initialize/fence`; all compare `state == INITIALIZED`.
- `_inspection_error` maps unknown states to `SYSTEM_RECOVERY_BLOCKED`/409, so a new non-INITIALIZED state fails closed everywhere without edits.
- `probe_control` is one rolled-back read transaction; never creates control.

## Exact contract

Append to types (after all existing content, nothing else edited; exactly two blank lines after the last dataclass, file ends with one newline):

```python
# --- B audited-reopen anchor-only inspection (S1) --------------------------
AUDIT_ANCHORS_BOUND = "audit_anchors_bound"
```

Add ONE public function in generation.py:

`inspect_anchor_binding(config: AppConfig) -> InstallationInspection`

Semantics — identical to `inspect_installation` for EVERY input, with exactly one exception:
- When `_inspect_anchors` would return `BLOCKED_ARTIFACTS` from the INSTALLED-control branch at 493-500 (install present, not prepared, marker present/parsed and ids equal, generation present, counter relation valid, active DB present, `artifact_count > 0`, `active_request_pending` False) AND the computed `pending` is `None`, return `InstallationInspection(state=AUDIT_ANCHORS_BOUND, marker_present=True, control_present=True, c8_tables_present=probe.c8_tables_present, pending_fence=None, artifact_count=scan.artifact_count, active_request_pending=False, active_db_present=True, snapshot=GenerationSnapshot(...same construction as the INITIALIZED return...))`.
- With non-None `pending` in that branch: unchanged `BLOCKED_ARTIFACTS` (pending fences are never audit-bound).
- All other outcomes (path/scan/unknown/marker invalid, lost anchor, partial init, counter mismatch, invalid control, active missing, FRESH, the not-installed artifact branch at 528-534, INITIALIZED with zero artifacts or with an active pending request) are byte-for-byte the same DTO as `inspect_installation` returns.

`AUDIT_ANCHORS_BOUND` is NOT INITIALIZED, NOT readiness, NOT a serving permission; it proves only the marker↔control↔generation binding plus a present active DB at inspection time. Artifact contents/ownership are out of scope (I1/I2 and S2 own them).

### Implementation shape (fixed, to keep one source of anchor logic)

- Add a keyword-only parameter to `_inspect_anchors`: `audit_bound_artifacts: bool = False`. Change ONLY the 493-500 branch, in exactly this form (existing return unchanged):

```python
        if scan.artifact_count > 0:
            if not probe.active_request_pending:
                if audit_bound_artifacts and pending is None:
                    return InstallationInspection(state=AUDIT_ANCHORS_BOUND, ...)  # local GenerationSnapshot(...)
                return _blocked_inspection(BLOCKED_ARTIFACTS, ...)
```
  No other statement of `_inspect_anchors` changes.
- Extract the current `inspect_installation` body into private `_inspect(config: AppConfig, *, audit_bound_artifacts: bool) -> InstallationInspection` with identical statements except the final call passes the flag. `inspect_installation(config)` keeps its signature/docstring and returns `_inspect(config, audit_bound_artifacts=False)`. `inspect_anchor_binding(config)` returns `_inspect(config, audit_bound_artifacts=True)`; its docstring MUST state: point-in-time observation with no lock of its own (caller holds the B lifecycle/maintenance lock and must re-check afterwards); AUDIT_ANCHORS_BOUND implies marker counter == active counter, no pending fence and no prepared generation, marker/control ids bound, active DB present at inspection; it performs NO request-phase, journal or artifact-provenance validation (terminal requests incl. staged-then-aborted also yield it); S2 must validate requests/journals/inventory and enforce Q4; never readiness or serving authority. `_inspect` has no docstring; its body equals the old `inspect_installation` body minus the docstring (which stays on the wrapper).
- One import addition: `AUDIT_ANCHORS_BOUND` as the FIRST name of the existing types import block (before `BLOCKED_ACTIVE_MISSING`).
- `__all__`: add `"inspect_anchor_binding"` between `"current_process_instance_id"` and `"inspect_installation"`; no other `__all__` change. No other import/function/class/provider/constant/error change. No product caller added. No new writes, sidecar behavior, locking, or marker/control mutation.

## TDD / worker tests (new file only, `@pytest.mark.integration`, synthetic tmp_path via existing helpers)

RED first (collection ImportError counts): the new file fails on missing API before production edits. Then GREEN. Copy any request helper locally (do NOT import from `test_system_recovery_generation.py`); use the same `make_config(tmp_path)`. Private `generation._inspection_error` may be imported. Canonical names: DB parent `crf_editor.db.crf-recovery-{stage|old|protection}-<32hex>` (`-wal/-shm/-journal` companion is a separate artifact), marker temp `.crf-recovery-installation.json.tmp-<32hex>`, upload `logos.crf-recovery-old-<32hex>` (no companions). Required behaviors:
1. initialized + one canonical artifact + no request → AUDIT_ANCHORS_BOUND; snapshot equals the snapshot returned by `initialize()` captured BEFORE creating the artifact; second case after `fence()` (counter >= 1) equals that fence result. `inspect_installation` still BLOCKED_ARTIFACTS/no snapshot with equal artifact_count; provider `load()` still raises.
2. Marker-temp leftover; multiple artifacts incl. a DB companion and an upload artifact → count preserved and equal to legacy.
3. Zero artifacts → both functions return equal DTOs (INITIALIZED).
4. Pending fences: inject failure (failing `_write_marker` → prepare_unfenced; failing `complete_generation_fence` → marker_advanced), RESTORE the monkeypatch, assert `inspect_installation(...).pending_fence` is the expected kind, THEN add the artifact → both BLOCKED_ARTIFACTS and equal. Plus pending + active (accepted, nonterminal) request + artifact → both equal (INITIALIZED with pending_fence set).
5. Each with at least one canonical artifact wherever reachable: lost/mismatched marker ids, counter mismatch (stale control copy; marker ahead), partial init, missing active DB, invalid marker, unknown reserved name, scan overflow, path overlap, fresh-with-artifact → equal DTOs, none AUDIT_ANCHORS_BOUND.
6. Active pending request (accepted, nonterminal) + artifact → both INITIALIZED and equal.
7. Terminal request (accepted then transitioned to `aborted_before_switch`) + artifact → AUDIT_ANCHORS_BOUND with active_request_pending False (pins the no-phase-validation contract).
8. No mutation, for an audit-bound case AND a blocked case: logical control reads (`read_install_and_generation` and existing public request/journal getters) happen OUTSIDE the byte window; byte snapshots (DB parent tree, upload/history roots, control root via `snapshot_tree`) taken immediately around the `inspect_anchor_binding` call only; exclude exactly `{"control.sqlite3-wal","control.sqlite3-shm"}` and assert 0600 for any present (pattern of existing test ~383-394). Missing control root case: no initialization, sentinel DB + one artifact → `system_backup_root` still absent afterwards, DB-parent tree equal, both functions equal BLOCKED_ARTIFACTS.
9. `_inspection_error` of the AUDIT DTO is SYSTEM_RECOVERY_BLOCKED/409.
No sleeps/skips/xfail; no weakened existing assertion; existing test files untouched.

## Main acceptance (independent of worker)

- Frozen preimages (generation/types SHA, new test lstat-absent), nonowned sources/oracles/HEAD/status stable.
- Structural audit: types = old bytes + exact appended constant block; generation AST: `inspect_installation` wrapper only; `__all__` gains exactly `inspect_anchor_binding`; `_inspect` body == old `inspect_installation` body except the final call's keyword; `_inspect_anchors` == old except signature kwarg and the single 493-500 branch; every other function/class AST identical; one import added.
- Independent main probes (written before handoff, RED on API absence): equality of both functions across a parameterized matrix of blocked states; audit-bound positive with snapshot; pending+artifact refused; no-mutation/no-create.
- Full gate: recovery/auth/isolation + all C7 + C6 callers as in I3 driver, format/F/diff 0, ten-module ratios held, generation missing <= 82 (370/452 baseline), types missing 0, every new/changed generation line covered, zero exclusions.
- Fresh local requested-Fable exact-diff review GO. Agy NOT RUN (privacy-safe invocation unavailable; recorded).

## Out of scope / still blocked

S2 maintenance audited reopen (Q3 baseline), startup audited resume, new drain with retained artifacts, stage/old/marker-temp provenance (Q4 C8 gate), source selectability, multi-pair receipts, abort-receipt publication, coordinator/API/UI, global floors/browser/native/production (F).

## Review record

Fresh local requested-Fable Plan reviewer a8d18db14309e8c4f (read-only, no runs): GO-with-changes. Main verified `__all__` (generation.py ~764), sidecar-exclusion pattern (test ~383-394), types file tail, `active_request_pending` counts nonterminal requests with journal (control ~3059-3068). All six required edits applied above. Agy NOT RUN (privacy-safe invocation unavailable). Requested alias is not identity proof.
