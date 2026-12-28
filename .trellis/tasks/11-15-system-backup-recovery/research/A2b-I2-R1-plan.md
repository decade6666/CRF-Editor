# A2b-I2 R1 — Deterministic Conflict Reasons and Returned Inventory

## Scope / authority

This is the first correction for a newly reproduced I2 determinism defect inside the original authorized pure-projection stage, not a new feature, public API or B/readiness adoption. Main owns integration/acceptance. One requested-Sonnet sole writer owns EXACTLY:

1. `backend/src/services/system_recovery_artifact_projection.py`
2. `backend/tests/test_system_recovery_artifact_projection.py` (append-only NEW tests; all existing bytes remain an identical prefix).

DO NOT modify types, I1, control, old tests/helpers, source callers, configuration, settings, dependencies, docs/task records, scripts/runners, Git or other worktrees. No install/build/full-suite/cleanup/live-data/service/credential/private-transfer actions. Any tool denial/block => STOP, no retry/rewrite/helper/provider/model/settings workaround. No recursive dispatch.

## Evidence / acceptance defect

Independent requested-Fable source/security reviewer aeae878c4f19d7772 completed after two API503 attempts and the human's separately authorized additional same-model retry. It returned GO for fail-closed safety with Low F1/order-dependent duplicate reasons and Informational F2/returned raw inventory ambiguity. No tests/writes/network/Git/tool blocks. Main does not treat GO as authority to waive explicit determinism.

Original I2 plan line112 explicitly requires normalized inventory roles/scopes/entries and the same normalized output/digest under input reordering; clarification123 says no bad duplicate wins. Main treats BOTH F1 and whole-result inventory normalization as acceptance-relevant, with no contract relaxation.

Main independently reproduced ALL THREE cases, unchanged source:
`/tmp/crf-c8-exec-8J0sYD/test_A2b_I2_R1_main_determinism.py`
Original exit1 / 3FAIL /0.69s, XML/log/exit `A2b-I2-R1-main-red.*`. Two duplicate-row permutations vary entry/pair reasons respectively (all classifications remain unknown); inventory permutation retains digest but changes returned inventory and whole DTO equality. Expected TDD RED, not failed repair. Preserve original probe/evidence unchanged; worker must not import/copy/edit private main tests.

## Reviewed technical advice / main synthesis

Local requested-Fable a9c87f0d31b40d5f8 gave NO-TOOLS notes-only GO with conditions. Agy NOT RUN because prior privacy-safe invocation is unavailable. This is delegated technical advice, not source verification or permission. Main source confirms plain frozen public inventory/scope dataclasses with no post-init/default validation, so an immutable normalized copy requires no types change.

1. BOTH duplicate branches (`_classify_entry`, `_classify_pair`) merge reasons from ALL matching protections, never `matches[0]`. Reuse a small private helper returning a set union to keep the two branches coherent. Both branches MUST still return unknown; global unknown override, every row and all occupancy remain unchanged. Existing final sorted reasons provide canonical ordering; reason vocabulary is bounded ASCII, preserve existing output order rather than introduce a different ordering contract. Exact identical duplicates retain prior reasons. No winner-selection or dropping conflicting rows.
2. AFTER existing strict inventory validation, build ONE immutable normalized copy. Sort each scope's roles first, then sort whole scope records by existing `canonical_bytes(_scope_primitive(...))`; sort whole entry records by existing `canonical_bytes(_entry_primitive(...))`. Keep every row, duplicate, optional identity, status, unknown_reserved_count and claimed digest unchanged. No recomputation/trusting of the I1 claim. Do not mutate any caller object. Use this normalized inventory throughout analysis, output and digest. Reuse existing frozen DTOs; stdlib `dataclasses.replace` is permitted if needed. Do not add dependency, I/O, class, exported API or generic framework.
3. Add only two small helpers for union/normalization as needed. Existing module nodes outside those helpers, the two duplicate branches, the single public validation/normalization assignment and any necessary `dataclasses.replace` import remain AST-identical. Existing types remain byte-identical. No unrelated refactor to satisfy length thresholds: the independent source review found one cohesive pure-projection responsibility despite1206lines.

## TDD / worker verification

- Append new behavioral tests BEFORE production changes; independently reproduce the two duplicate branches and whole-returned-DTO inventory permutation with original implementation, record honest original exits.
- Exhaustive SMALL permutations (n2/n3), not a combinatorial explosion: protection rows, pairs, fence observations, inventory scopes/roles/entries; cover valid multi-row frames and duplicate/orphan frames. Check whole result/digest equality, sorted deduplicated union includes both differing reason sets, all conflicting outputs unknown/globalblocked, all rows preserved, caller nested DTO identity/equality unchanged, original claimed digest preserved. Repeated application is idempotent and a real inode change still changes digest. Existing tests must remain byte-prefix identical; reuse existing itertools/replace imports and helpers read-only.
- Target only appended tests then entire projection test file and affected inventory/control-history/control-artifacts suites; scoped coverage types+projection, preserve types356/356 and projection ratio>=601/626, no exclusions/newskip/noqa/timeout inflation or old-test rewrites.
- Exact TWO files scoped Ruff format/check configured rules and F, final targeted runtime after any edits. Use existing approved venv and `/tmp/crf-a1-pytest.sh`; backgroundjobs off/no cache/bytecode, unique `A2b-I2-R1-worker-*` evidence names, preserve original RED and intermediate failures. No whole C7/C6/build/install.
- Report actual file changes, commands/original exits/XML/counts/coverage integers/missing lines, TDD limitations, any blocked check. No product changes after final checks without rerunning affected checks. Stop after handback; no commit or records writes.

## Main gate after handback

Freeze/preimages/plan hash: `A2b-I2-R1-main-before.json` under the retained temp evidence root. Main audits exact two-file scope, old-new-test byte prefix, allowed AST deltas and every frozen nonowned source/oracle/status. Rerun unchanged THREE independent RED probes to GREEN, existing six probes and exact ten-module full recovery/C7/C6/quality gates; all ten immediate module ratios nondecreasing, each>=80%, zero exclusions and source/status stability. Fresh bounded independent source/security diff review before acceptance. Original backend/frontend global floors remain F. No I2 acceptance until actual evidence and original findings reconciled; B/source/caller/readiness/cleanup remain unchanged.
