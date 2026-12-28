# B-S1 Main Gate — Anchor-Bound Audit Inspection

## CURRENT — S1 ACCEPTED ONLY as unused read-only `inspect_anchor_binding`

Not reopen/S2, startup, readiness, source, cleanup or whole C8. Sole requested-Sonnet writer returned/quiescent; exact three paths. Main structural audit v2 exit0; main probes v3 12 PASS; fresh requested-Fable exact-diff review GO (no substantiated defects). Full driver: all six children exit0 (816 recovery / 623 C7 / 463 C6 PASS + 25 default measurement SKIP, format/F/diff 0), inputs stable — but driver original aggregate **exit 1** from its own new-line predicate; reconciliation exit0 shows the two flagged lines are the verbatim-moved `inspect_installation` body lines already missing in the I3 gate; genuinely new lines fully covered; generation missing 82 == baseline. No writer/reviewer active. C8 IN_PROGRESS.

## Scope / frozen inputs

Worktree `/home/decade/crf-editor-c8-exec`, branch `task/system-backup-recovery-exec`, HEAD `e32c4663fa4a67aa47ffec4a5641d6b1f20d679d`. Plan `B-S1-plan.md` SHA `6b46ffa315033068627f00bb1390ad7fe9abb18ad131b16f3059973e8e4d53b4` (fresh Fable Plan review GO-with-changes, six edits applied before freeze). Freeze `B-S1-main-before.json`: 654 sources / SIX C / SEVENTEEN main oracles, preimages generation `e5c985e4…`, types `1e0bc7a6…`, new test lstat-absent.

Post hashes: generation `279ff3899c277b76f811c749e3baf4b1233d78e32a7c7678d5ea28f5cbc6395f`; types `312e5eaf9ae4175e24e8f62856387d868dbf4aef47d070fa33d0f36f9117d5c2`; new test `3592165018b6b0277e791b7c43a9fd82836ef86975cbc83baeecb6bd6b16ffac` (24 cases).

## Main verification (evidence `/tmp/crf-c8-exec-8J0sYD`, no cleanup)

- Structural audit: `B-S1-main-audit.py` v1 exit1 = main-script TypeError (`ast.dump` of a list), preserved as `-v1`; v2 exit0 (`B-S1-main-handoff-audit.json`): 652 nonowned/oracles/status unchanged except new test; types identical prefix + exact constant; `_inspect` body identical to old body except flag keyword; `_inspect_anchors` identical except kwarg + single guarded branch with exact DTO fields; other functions/classes identical; one import + one `__all__` name; docstring terms present.
- Probes: pre-handoff API-absence RED v2 exit1/12 (v0 syntax-error and v1 preserved). Post-handoff v2 exit1: 3 failed/9 passed, all three main setup bugs (stale-control artifact created before `provider.load`, directory unlinked, sidecar-bearing control root inside byte window). Amended v3 SHA `92170bb4…` (setup + plan's exact two-sidecar rule with 0600 assert; no expected-behavior assertion weakened; frozen v2 copy `B-S1-main-probes-v2-frozen.py`), 12 PASS exit0. `B-S1-main-prepare-gate-v2.py` records the amendment explicitly.
- Full driver `B-S1-main-verify.py` aggregate exit **1**:

| Gate | Actual | Seconds |
| --- | --- | ---: |
| Recovery/auth/isolation/probes + coverage | 816 PASS / 0 SKIP | 220.1 |
| All C7 | 623 PASS | 230.5 |
| C6 callers | 463 PASS + 25 default measurement SKIP | 64.6 |
| Ruff format / F-only (three paths) | PASS | <1 |
| git diff --check | PASS | <1 |

Ten-module 6056/6962, zero exclusions, every module >=80% and all ten prior ratios held; generation 376/458 missing 82 (baseline 82), types 364/364. Failing predicate flagged lines 579, 591; `B-S1-main-coverage-reconcile.py` exit0 maps them to preimage 556/568, both missing in the I3 gate; genuinely new lines (`inspect_anchor_binding`, wrapper, guard) missing none. Acceptance inputs before/after equal.
- Configured lint: worker reports the identical pre-existing SIM102 set (line shift only).

## Independent review — GO

Fresh requested-Fable read-only reviewer: new state only at the guarded branch where legacy returns installed-branch BLOCKED_ARTIFACTS with pending None and no active request; legacy callers unchanged; docstring covers all plan contract terms; tests reach the branch with artifacts in every blocked case, both pending kinds ordered correctly, terminal aborted case, exact sidecar windows, missing root not created; no new IO/leak. Non-blocking nits retained (not fixed): providers not closed in `finally` in several tests; one literal error code string; control_id-only mismatch not covered; pending+active case uses `monkeypatch.undo()`. Agy NOT RUN (privacy-safe invocation unavailable); requested aliases are not identity proof.

## Remaining boundaries

S2 audited reopen (Q3 baseline, Q4 refusal), startup resume, new drain with retained artifacts, stage/old/marker-temp provenance (C8 completion gate per Q4), source selectability, receipts, coordinator/API/UI, global floors/browser/native/production (F). No Git/live/config/deps/settings/cleanup/private transfer.
