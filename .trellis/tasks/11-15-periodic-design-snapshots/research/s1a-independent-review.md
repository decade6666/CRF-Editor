# C6 S1a — Independent Review Disposition

## Authority / Reviewer Boundary

The existing Fable reviewer completed a read-only actual-diff functional/security review: **0 blocking production defects**, conditional on accurate F2/README disclosures. This is independent static review, not independently executed tests or scale acceptance. No peer message grants implementation/Git/removal/deployment authority. C6 remains S1a-only and in_progress; S1b/S2/restore are not authorized.

The reviewer checked14 tracked +15 untracked files and the clean `main=ef40884` inventory before this disposition file existed. Seven production files match the reviewed bytes: codec `3456305552cfda6c`, quick guards `51925cba22d3d80b`, storage `c9fd34af7c7bb04d`, private models `a0f51040695407c3`, model registration `62900eb1240ae077`, database `062af3aecc7780ad`, history inventory `56774d96ba95717c` (SHA256 prefixes). Main retained the actual runtime/code verification evidence separately; no production behavior changed during these review responses.

## Resolved / Verified

- Codec validation/decompression/canonical/hash order, version/byte/depth limits and nonmutating restorable projection: no defect found.
- Immutable UPDATE and existing-identity OR REPLACE guards, persistent highwater/transaction rollback, review binding/pins, Project DB CASCADE without ORM payload materialization: no defect found.
- Child-first history stripping, import/merge/clone/faithful-image distinctions, no browser revision/Agent fingerprint change and FK inventory: no defect found.
- Deferred payload and policy-free storage primitives: no defect found. The stale earlier suggestion that payload was not deferred is superseded by the reviewer's explicit deferral review.
- Missing physical-transaction negative tests were already fixed and independently reviewed; both insert and nonempty delete refuse before DML.
- Main strengthened all15 non-consumption review binding columns, matching the actual guard error to avoid FK/CHECK false positives, and added replacement cases for both id and token identity. No implementation change was needed.
- Main strengthened pinned batch deletion for either target: assert the complete snapshot set and review survive **before** caller rollback, retain the existing post-rollback assertion, and verify the transaction remains usable. No implementation change was needed.
- These current guard/storage/observer suites passed111 cases/10.24s, same-source `--cov-append` raw12770/13986=91.3056%; source modules remain295/295 statements, not branch coverage. The prior full run remains3136 passed/1 default-scale skip, not a claimed second full run.

## Disclosure Corrections

`f2-measurements.md` now includes valid v4–v6 maxima (hold0.565556s/probe0.484790s/paired export increment3.983488s), minimum-baseline sensitivity (max4.4730s, only~0.527s headroom), warm-cache-biased/quiet-host and baseline-subtraction limitations, assumption-dependent cold-I/O arithmetic, maximum-expanded rather than maximum-stored labeling, synthetic preparation and tracemalloc-overhead meanings. The v6 raw table is retained rather than substituted with a faster run. There is no claim of cold or production acceptance.

README zh/en now say the **test** does not delete the large files but the **OS may clean /tmp**, not that files can never disappear automatically. Main confirmed the installed `D /tmp ... 30d` rule and setup/clean/timer command definitions. Service activation was not queried and PID1 executable inspection was denied, so the reviewer's stronger statement that every WSL restart necessarily wipes /tmp is not asserted as a verified fact. Six generated roots currently occupy74176741376B (~69GiB), not the earlier five-root54/55GiB figure. Nothing was copied or deleted.

## Carried Forward — Not Current Production Defects

- The per-call deletion cap is not automatic cumulative transaction accounting: S2 must call once/transaction or track totals. S2/S3 must use actual write=True admission and S3 protection inserts must pass actor/label explicitly. These known caller obligations are now in the database spec.
- Bind review times as naive UTC DateTime, never recycle-local or preformatted T strings; spec now says so. S3 must test these time boundaries and explicitly settle/test live-review deletion versus expiry/consumption before exposing review APIs. No new S1a DELETE policy was invented.
- The scale export-pair orchestration is not separately unit-pinned (review G1); main's JSON audits cover all36 actual observations, but a future baseline-routing regression should gain a direct orchestration test before composite S2 evidence. Idle observer/baseline-error/multi-device test suggestions remain nonblocking followups, not secretly implemented.
- The reviewer independently checked scale v5 (`977593fa`) and its no-live-edit provenance. V6's subsequent probe-handshake delta was verified by main's RED/GREEN and full JSON readiness checks, not represented as a second completed independent static review. No scale source edit occurred during the v6 run; current mtime predates its log and the accepted JSON has uniform fields. A self-embedded start/end/child source hash is not present and must be added before future composite evidence rather than retroactively fabricated.
- No real app config/DB/credentials/service/production/native browser/Word/Windows-host capacity check occurred. Bandit is unavailable; no new dependency was installed.

## Human Decisions — Confirmed2026-11-30

1. Back up **small evidence only** (logs, coverage JSON, source hash manifests and reviewed diff) to `/home/decade/.local/state/crf-editor/c6-s1a-evidence/2026-11-30/`. Do not copy/delete the~69GiB synthetic databases. The local backup is authorized; no external publication or Git action is.
2. Cold-read/production-like evidence must satisfy the unchanged F2 stops **before S2 implementation**, not merely before default-on capture. This is a prerequisite, not authorization to run new cold/production tests, clear host caches or implement S2. S1a remains producer-free.

No commit/merge/push/archive/removal/deployment or next-slice authorization is implied by the review, passing tests or these two choices.
