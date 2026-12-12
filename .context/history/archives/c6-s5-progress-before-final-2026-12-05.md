# C6 S5 — Docs Sync, Final Verification and Acceptance Matrix: Plan and Progress

## Authority / Scope

- The human's "继续" (2026-12-05), after the S4d report, starts S5 under the standing delegation: the lead decides routine points, Opus reviews are advisory, and high-risk choices go back to the human.
- S5 is defined by `implement.md:32` and `research/c6-continuation.md:24`:
  - synchronize README zh/en, module docs, `.claude/index.json`, the cross-stack §16 restore-only pointer exception and §§17–19 with the actual C6;
  - review the actual diff for security;
  - compare raw coverage with identical configuration (≥80%, no decrease);
  - deliver a requirement → evidence matrix and the honest remaining limits;
  - hand C5 B9/B10–B12/B15 real acceptance to its owning workflow.
- No product code or test change, no commit, merge, push, deployment, Trellis archive, real data, 8888, credentials or threshold change.

## Inventory (verified 2026-12-05, before any edit)

- Worktree state: 151 status entries, HEAD and main `ef40884`, 1 stash. The newest backend file is from 12-04 13:36, older than the S3b-3 r2 full run (12-04 14:17). S4 changed only frontend files.
- Stale statements, found by a pattern search over the docs:
  - `README.md` / `README.en.md`:
    - `:301` says 5-minute snapshots and restore are "not yet provided";
    - `:321`, `:325`, `:326`, `:328` and `:329` say "no page entry" or formal-only comparison;
    - `:336`, `:340` and `:341` describe formal-only selection and say restore is absent;
    - the C6 test commands stop at S1b (`:572–579`).
  - Root `.claude/CLAUDE.md`:
    - `:38` says "no restore UI yet";
    - `:39`, the frontend responsibilities, has no C6 host;
    - Core Capabilities has no C6 bullet;
    - `:56` and `:137` describe a "future C6 caller";
    - the `:138` pointer says "formal-only comparison";
    - `:135` (§16) does not mention the restore exception;
    - Testing Strategy has no C6 line;
    - there is no Change Log entry.
  - `backend/.claude/CLAUDE.md`:
    - `:22` says "future C6 caller";
    - `:29` says "S1a-only" and "restore/policy UI remains unimplemented";
    - `:31` says "UI and README remain S4";
    - `:49` says "future C6/C7 handoff; no … restore".
  - `frontend/.claude/CLAUDE.md:93`: the S4d walk is still pending.
  - Contract:
    - §17 `:1363` and `:1458–1461` and §18 core `:1541` describe the rotate+advance caller as future;
    - §16 `:1207–1214` already holds the restore-only exception and both audit names;
    - §19 `:3100` and `:3106` already state mixed selection with the formal-only Word report;
    - found by the plan review (F1), missed by the first search: `:1211` ("S4 copy may clarify"), `:2447` ("UI gloss is deferred to S5"), `:2797` ("the live browser walk is S4d") and `:2974` ("No live-browser evidence (S4d)").
  - Specs, also from F1: `.trellis/spec/backend/database-guidelines.md:655` ("not a snapshot producer, policy/job, reader API or restoration engine") and `:701` (S1b only), and `.trellis/spec/backend/index.md:18` (S1a/S1b pointer only). The first search wrongly reported no stale spec hits.
  - `agent_bridge/README.md:64–71` lists `APPROVAL_REJECTED` without the administrator retirement and restore sources (F2).
  - Configuration: C6 adds only the `design_history.quick` YAML policy (`backend/src/config.py`); no `CRF_*` variable, so `.env.example` and `deploy/crf-editor.env.example` need no change. `CRF_DISABLE_BACKGROUND_JOBS` (pre-existing) stops all three loops: recycle-bin cleanup, the DOCX temp sweep and quick history (`backend/src/background_jobs.py:160–171`).
  - Database export copies only product tables; `HISTORY_PRIVATE_TABLES` includes the quick tables (`database_export_service.py:25,75`), so export temp files do not grow with quick history. The runtime database does.
- `.claude/index.json`: every one of the 101 changed or new code and test files is indexed; routes are listed per router file. The 3 non-existent paths are deliberate ignore entries. Only the timestamp and version need a bump.
- Baselines for comparison:
  - backend: S3b-3 r2 `/tmp/crf-c6-s3b3-full-r2.log:206–209`, 4149 passed / 32 skipped, 92.7318% all / 92.8448% `src`;
  - frontend: S4c-2b `final2`, coverage `/tmp/crf-c6-s4c2b-coverage-final2`, compared with `/tmp/crf-c6-s4a2-cov-compare.mjs`;
  - pre-C6 (F6), for the "no decrease" claim across the whole task: backend 12472/13688 = 91.1163% (`.trellis/tasks/11-29-restore-write-guard/import-verification.md:18,69`); frontend RWG v5 statements 8729/9786, functions 2486/2737, branches 6608/8039, lines 7483/8063 (`:76`).
- Tests that read the edited docs: only `frontend/tests/portDefaults.test.js` reads README content. `wordPageGeometry.test.js` mentions CLAUDE.md in a comment only, and the backend weekly-release tests use synthetic file names. The backend full run therefore starts before the doc edits (code frozen since S3b-3); the frontend runner runs after them.

## Decisions (lead; amended after the plan review)

- **D1. Docs only.**
  - These items are explained in the README now:
    - S4b-2: the terms 数据快照 and 快速记录, and the 留档 wording on comparisons that include a quick record;
    - S4d: the two 设计校验值 labels.
  - The UI wording pass for them is a post-C6 follow-up, because tests pin those strings and changing them is code work outside `implement.md:32`. This supersedes the S4b-2 commitment "A UI gloss is deferred to S5" (contract `:2447`), which becomes a pointer to the follow-up (F7).
  - The C3 duplicate-label heading stays a C3 follow-up.
- **D2. Contract.** No normative body is rewritten.
  - The stale "future caller" sentences in §17 and §18 core become pointers to §18 C6 S3b-2b.
  - The F1 lines `:1211`, `:2447`, `:2797` and `:2974` become status sentences that point to the S4d walk or the follow-up list.
  - §16 receives only the wording follow-up pointer at `:1211`; its restore exception and audit rules are verified unchanged. §19 is verified, not edited.
  - F8: the Quick Reference and Tests Required tables get C6 rows only if they already carry §17–§19 rows; otherwise the omission is recorded here (decided when the tables are read).
- **D3. README zh/en.**
  - Move the C6 bullets out of 管理员正式留档 into a new section, 快速设计历史与项目恢复 / Quick Design History and Project Repair, placed before 历史差异对比. In it:
    - correct the stale entries and name the page entries;
    - add the restore flow: preview, the expired-proposal step, second confirmation, apply, outcomes and receipts, old pages, the two checksums, endpoints, and limits and acceptance scope.
  - Fix `:301`, `:336`, `:340` and `:341`.
  - Add one 主要功能 bullet, the S2/S3/S4 test commands and one MCP-chapter line on restore retirement.
  - F3: short operator notes in 升级流程 (capture turns on at restart; no capture-only switch), 备份 (quick history lives in the runtime database and is excluded from product exports; project repair is not a backup) and 上线安全注意事项 (single process; the final-purge write-lock decision before non-test enablement). No env-example change.
  - F2: one line in `agent_bridge/README.md` that `APPROVAL_REJECTED` can also come from administrator retirement or restore.
  - The English file mirrors the Chinese.
- **D4. Root `.claude/CLAUDE.md`.**
  - Fix the stale lines and pointers above.
  - Add one Core Capabilities bullet, one Testing Strategy line and one Change Log line; the narrative goes to `.context/history/archives/claudemd-changelog.md`.
  - Bump the date and stay under 40k characters.
- **D5. Module docs** (stale lines above, plus dates), **specs** (`database-guidelines.md:655,701`, `backend/index.md:18` as status pointers) and **`index.json`** (timestamp and version only). F10: module docs get no new slice labels, counts or dates beyond the fixed lines.
- **D6. Verification.** Temporary `/tmp` runners copy the earlier scripts:
  - backend: full suite with coverage, plus `ruff format --check`, with the scale and measurement variables unset (F6: 4149/32 expected, or any difference explained);
  - frontend: node, lint, build, coverage, compare and `npm test`;
  - docs: JSON parse, index path existence, the paths and commands cited by the edited docs, root CLAUDE.md size, `git diff --check`, and no `8000` in either README;
  - F9: a redacted gitleaks scan over the whole future commit set (tracked diff, untracked files, archives and research), not only the changed docs.
- **D7. Reviews (Opus, read-only, advisory).**
  - This plan (done; dispositions below).
  - A whole-C6 production-code security and diff review, run in parallel because the code is frozen.
  - An actual-delta review of the docs, the matrix and the verification at the end.
  - F11: under the human's instruction (`s2-plan.md:5`) the "Fable final review" of the plans maps to these Opus advisory reviews; their findings are references, and the lead decides.
- **D8. Matrix.** C6-R1–R11 and C6-AC1–AC12 each map to an evidence anchor and two columns (F5):
  - evidence type: hermetic unit/API, real-SQLite concurrency or fault, mutation probe, synthetic measurement, mounted component, isolated live walk (S4d, synthetic data);
  - status: proven; partial (the unproven clause named); not exercised live (automated only); handed off (C5, C7); human-accepted weaker evidence; accepted known limit; human decision pending (M4).
  - IDs whose clauses differ are split into clause rows (AC12 in particular). The matrix also lists the still-open backlog items.
- **D9. Records.** This board, the `task.json` description and the session log. The log is at 19,299 characters, so its exact copy goes to `.context/history/archives/c6-session-through-s4d-2026-12-05.log` before the S5 entry, following the existing Archive Index pattern.

## Plan Review Dispositions (Opus, advisory, 2026-12-05)

Verdict: GO with changes (5 MEDIUM, 4 LOW, 2 OPTIONAL). Every cited anchor was re-read by the lead before acceptance.

| # | Sev. | Finding | Disposition |
| --- | --- | --- | --- |
| F1 | MEDIUM | Stale spec and contract text the first search missed | Accepted; inventory corrected; fixed as status/pointer sentences (D2, D5) |
| F2 | MEDIUM | `agent_bridge/README.md` does not say `APPROVAL_REJECTED` can come from retirement or restore | Accepted; one line (D3) |
| F3 | MEDIUM | Operator sections lack upgrade, growth and single-instance notes | Accepted; short notes pointing to the new section (D3). The "export temp growth" part is rejected: exports copy only product tables (inventory) |
| F4 | MEDIUM | No C5 handoff record | Accepted; section below; no C5 file is edited |
| F5 | MEDIUM | One status column hides partial and handed-off clauses | Accepted; two columns and clause rows (D8); sent to the matrix agent |
| F6 | LOW | Cite the pre-C6 baselines too | Accepted (inventory, D6) |
| F7 | LOW | D1 silently drops the S4b-2 "UI gloss to S5" commitment | Accepted; recorded in D1; contract `:2447` fixed; follow-up list below |
| F8 | LOW | Contract summary tables lack C6 rows | Accepted conditionally (D2) |
| F9 | LOW | gitleaks only over changed docs | Accepted; whole commit set (D6) |
| F10 | OPTIONAL | No new slice labels or counts in module docs | Accepted (D5) |
| F11 | OPTIONAL | Name the review mapping; note bandit and the adapter suite | Accepted: D7; bandit is not installed and no dependency is added; the `agent_bridge` suite is not run because C6 changes no adapter or wire contract |

## C5 Handoff (record only; C5 files are not edited)

- Owner: `.trellis/tasks/11-15-browser-delivery-regression` (status `planning`, no branch). Its real-acceptance items are `design.md:23–29`.
- C6 evidence that C5 can reuse, and what C5 still has to run live:

| Item | Reusable C6 evidence | Still needs a real C5 run |
| --- | --- | --- |
| B9 (390px, `/crf/` smoke) | Component mounts; the S4d desktop walk at `/` | Everything: S4d used no narrow viewport, no mobile layout and no subpath |
| B10 (real five-minute check) | S2 hermetic capture/round tests; S4d saw the real 300 s loop capture committed states (`s4d-progress.md:42–47`) | An owner's unsent draft staying uncaptured, an unchanged round with no duplicate, and no files. There is no force-tick endpoint: the policy PUT starts nothing, so C5 waits real rounds |
| B11 (age/size cleanup preview) | S1b API boundary tests; S4a-2 mounts; S4d read one empty preview | A non-empty plan and the size rule live. The "full30" default is C7 scope |
| B12 (quick repair) | S3a/S3b API, concurrency and fault tests; S4c-2 mounts; S4d two restore round trips with old-page refusals (`s4d-progress.md:53–70`) | Cancel, a third-owner write between preview and confirm (stale review), old-ID commands, current owner/auth/private replay preservation |
| B15 (non-admin and role loss) | API 401/403 assertions in each C6 route's API test file, with role and auth-version changes in `test_design_quick_history_api.py:293,454`; the Agent manifest (`schemas/agent_tools.py`) has no history, baseline or restore tool | Ordinary user and Agent attempts, a late request after role loss, and the admin other-owner flow, all live |

## Deferred UI Wording (post-C6 follow-up; code work outside S5)

- The backend warning says 数据快照 while the UI says 快速记录 (contract `:2447`).
- The comparison hints that say 留档 also apply to quick records (S4b-2).
- Both checksums are labelled 设计校验值 (S4d, `s4d-progress.md:87`).
- A retired or restored-away proposal reads to the Agent as an ordinary owner rejection (contract `:1211`; security review SEC-H4).
- The C3 duplicate-label heading (C3's own follow-up).

## Security and Diff Review (Opus, advisory, whole C6 against `ef40884`)

- Result: no CRITICAL or HIGH finding. The review found authorization (current-admin on every route, re-authorization after `BEGIN IMMEDIATE`), isolation (one 404 per route), closed DTOs and body caps, bound SQL with quoted constant identifiers, token handling (`secrets.token_hex(32)`, hash-only storage, no logging, non-reactive frontend closure), request-id scoping, lock order, foreign keys, file access and XSS all clean.
- The lead re-read every cited anchor for SEC-M1, SEC-L1 and SEC-L2 and confirmed them (SEC- prefixes distinguish this review from the S5 documentation review):
  - the free-space gate is `shutil.disk_usage(...).free` (`design_quick_capture_service.py:149–154`), used by capture (`:426`) and restore (`design_restore_apply_service.py:703`);
  - the default policy keeps 7 days with the size rule off (`config.py:230–243`); the engine sets no `auto_vacuum` (`database.py:66–78`);
  - every round decodes each active project's latest scheduled snapshot (`design_quick_capture_service.py:200–226`) inside the non-waiting heavy slot (`:555–559`, `design_baseline_state_service.py:64–67`).

| # | Sev. | Finding | Disposition |
| --- | --- | --- | --- |
| SEC-M1 | MEDIUM | Any project owner's edits drive quick-history growth with no per-user or per-project default bound; each capture/restore tests 1 GiB + 2× its stored snapshot bytes against shared disk space. Below 1 GiB, all projects' new captures and restores are blocked; unchanged checks need no new snapshot | Introduced by C6, design gap. Not fixed in S5 (docs only). Documented as a limit in README zh/en; added to the human pre-upgrade decisions with M4 |
| SEC-L1 | LOW | Deleting history or tightening the policy frees SQLite pages, not filesystem space, so the floor stays breached until an operator grows the disk or runs VACUUM | Same: documented limit; pre-upgrade decision |
| SEC-L2 | LOW | Each round fully decodes every checked project's latest scheduled snapshot; long rounds may repeatedly make admin preview/apply return `409 BASELINE_BUSY` (shown as "busy, not executed, retry") | Same: documented limit; pre-upgrade decision. The S2 measurement covered one project only |
| SEC-P1–P3 | LOW/info | Global `ValueError` text handler; config replacement semantics; the admin full export still carries password hashes | Pre-existing, outside C6; reported, not fixed |
| SEC-H1–H4 | optional | Policy PUT has no log line; detail/comparison decode without a memory semaphore; a proposal flood keeps restore stale; Agent sees an admin retirement as an owner rejection | Post-C6 follow-up list (SEC-H4 already in the wording list) |

## Not Decided Here (human)

- M4: whether the roughly 2.9 GB final-purge hard delete (about 5 s) is acceptable before any non-test upgrade/enablement (restart enables the job by default).
- SEC-M1, SEC-L1 and SEC-L2: whether the shared disk-space exposure, unbounded default growth and long rounds are acceptable, or need an authorized follow-up slice (for example a default size rule, per-project/per-owner budget or slot fairness), before any non-test upgrade/enablement.
- Commit, merge, push, deployment, archive and worktree or branch removal.
- Strict host-cold or production-like evidence, which is blocked locally.
- Cleanup of the retained `/tmp` evidence after commit.

## Progress

- [x] Opus approach review of this plan; dispositions; lead GO.
- [x] Docs edits (D2–D5), including F1–F3, F7 and F10. F8: the contract's Quick Reference and Tests Required tables carry no §17–§19 rows, so no C6 row is added there.
- [x] Verification (D6); results below.
- [x] Security and diff review (D7) and the matrix (D8, `research/c6-evidence-matrix.md`).
- [ ] Opus actual-delta review; fixes; acceptance; records (D9).

## Verification (2026-12-05)

| Check | Command or method | Result |
| --- | --- | --- |
| Backend full suite + coverage | `/tmp/crf-c6-s5-backend-full.sh r1` (scale/measurement variables unset; log `/tmp/crf-c6-s5-full-backend-r1.log:345–348`) | 4149 passed, 32 skipped, exit 0 (711.89 s). Coverage 16359 statements / 1189 missed = 92.7318%, `src` 92.8448%: identical to S3b-3 r2 (no backend code change since) and above the pre-C6 91.1163% |
| Backend format | `ruff format --check .` (same script) | 295 files already formatted, exit 0 |
| Frontend | `/tmp/crf-c6-s5-verify.sh r1` (summary `/tmp/crf-c6-s5-verify-r1/summary.txt`) | node 1194/1194 (includes the README-reading `portDefaults.test.js`); lint 0 errors, 3185 warnings (unchanged); build clean; vitest 72 files / 1597 tests; `npm test` green |
| Frontend coverage | compare against `/tmp/crf-c6-s4c2b-coverage-final2` | No decrease (total and `src`). Total lines 8502/9093 (93.50%), statements 9928/11017 (90.12%), functions 2814/3074 (91.54%), branches 7512/8974 (83.71%), each above the pre-C6 RWG v5 baseline |
| Secrets (initial scope only) | `gitleaks dir` with `.gitleaks.toml`, `--redact`, over the 154 changed/untracked files copied at 18:14 | 0 findings (`/tmp/crf-c6-s5-gitleaks-r1.json`). This copy predates the new changelog and later record edits; it is not the final-set scan (S5-DOC-M3) |
| Docs | Python checks | `index.json` parses (version 1.4.4); its 569 path-like strings all exist; every file path cited in the S5-added lines exists (`config.yaml` excluded: a runtime file); `git diff --check` clean; new research files have no trailing whitespace; no `8000` in either README; root CLAUDE.md 33,898 characters; zh/en new sections have 17 matching bullets |
| Not run | — | `agent_bridge` suite (no adapter or wire change); bandit (not installed; no dependency added); browser walk (S4d already done; S5 is docs only) |

## Actual-Delta Review Dispositions (Opus, advisory)

No CRITICAL/HIGH; 3 MEDIUM, 16 LOW (L12 optional), and 2 pre-existing wording issues. The lead checked the cited code/contract boundaries rather than treating the suggested text as authoritative. IDs below use the `S5-DOC-` prefix, distinct from SEC findings and export-H1.

| ID | Finding | Lead decision / fix |
| --- | --- | --- |
| M1 | Old-page refusal described as universal | Accepted: protected existing-content writes only; additive and project-level exemptions named in zh/en. New-project writes are not described as writing into the restored project |
| M2 | No receipt described as permanently not executed | Accepted: proves no commit at lookup time only; a not-yet-admitted POST may still commit. Check receipts; never resubmit automatically |
| M3 | Initial gitleaks scope predates later files | Accepted: narrowed the initial claim; a separate final-set scan runs after D9 |
| L1 | >5000 proposals seems always unblockable | Accepted: unexpired proposals count, but retirement requires ≥2 h expired or no expiry. Owner rejection also needs pending/unexpired/unchanged-content conditions |
| L2 | Wrong checksum label locations | Accepted: snapshot-content (details/target/receipt list), restorable-content (details), restore-result (preview/success). Rejected the suggested blanket "all unequal": preview and success share the result value; other unequal values are not failure evidence |
| L3 | One refusal toast presented as universal | Accepted: deleted/renumbered objects may fail resource checks first; message can differ |
| L4 | Loop regression missing from README command | Accepted: added `test_quick_history_loop.py` in both languages |
| L5 | S2b claimed to flag `stop` | Accepted: `stop` disclosure scoped to S3a/S3b timing measurements |
| L6 | Agent rejection and re-preview guidance imprecise | Accepted: expired-retirement subset vs restore set; latest fingerprint and new `request_id` for a new proposal |
| L7 | Default-on upgrade and initial snapshots underdisclosed | Accepted: decide before upgrade/restart; startup attempts initial snapshots for owned active projects |
| L8 | Free-space and diff-budget precision | Accepted: 1 GiB + 2× this operation's compressed stored bytes; no-space blocks new captures, not unchanged checks. 20,000 counts differences + rebound entries, 8 MiB the whole preview JSON |
| L9 | Module doc gained process narrative | Accepted: replaced the S2/cold narrative with the evidence-matrix pointer |
| L10 | AC10b pointed to absent acceptance section | Accepted: final Acceptance section and explicit matrix status; no placeholder status |
| L11 | Two meanings of H1 mixed | Accepted: `export-H1` vs `SEC-H1`; cold-evidence limit split into a separate bullet |
| L12 (optional) | R1/AC1a grade above no-file evidence | Accepted conservatively: restore proven, capture/cleanup weaker (only DB-directory side-file assertion) |
| L13 | D2 says §16 not edited | Accepted: §16 wording pointer only, normative exception unchanged; §19 verified unchanged |
| L14 | Covered/total and total/missed notation mixed | Accepted: changelog uses covered/total throughout |
| L15 | Changelog Not Walked list incomplete | Accepted: proposals, non-empty cleanup, queued/in-flight and additive writes included |
| L16 | `design_quick_*` misses model filename | Accepted: explicit model and separate schema/service patterns |
| P1 | Old "development API" wording | Accepted: page/API behavior, no real-configuration operation claimed |
| P2 | Frontend docs equate missing receipt to not applied | Accepted: same lookup-time limitation as M2 |

Lead self-check additionally corrected "record-only timing/scale" in the root docs/changelog: timing is record-only; the separate opt-in scale suite still enforces its unchanged gates. No code, thresholds, dependencies or acceptance criteria were changed.
