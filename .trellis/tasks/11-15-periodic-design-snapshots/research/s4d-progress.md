# C6 S4d — Live-Browser Acceptance Walk: Progress and Evidence

## Authority / Approach

- Existing task `11-15-periodic-design-snapshots`; worktree `/home/decade/crf-editor-c6-s1a`, branch `task/periodic-design-snapshots`; everything uncommitted.
- Plan: `research/s4-plan.md`, "S4d — Live-browser acceptance (human-gated)" (lines 371–378), M-5 (lines 102–104) and D-6 (line 133). Started after S4c-2b acceptance (2026-12-05) on the human's "继续".
- The human's formal AskUserQuestion answers (2026-12-05):
  - credentials: "授权生成（推荐）" — three random one-time values (admin password, owner password, JWT secret) in a 0600 private file, never displayed, used only by the throwaway backend;
  - writes: "同意，仅限临时库（推荐）" — on the /tmp throwaway database only: one policy save, one quick-record deletion, two restores (to an old snapshot, then back through the protection) and the old-owner-page check; afterwards stop the backend and browser and keep only this latest test database.
- Deviation from the plan text (stated in the approved question): the throwaway backend serves the built `frontend/dist` instead of the Vite dev server, because `frontend/vite.config.js` proxies `/api` to the real 8888 service.
- No code, test, spec, PRD or AC change in S4d. The lead ran the walk; there was no other writer.

## Setup (isolation)

- Root `/tmp/crf-c6-s4d/` (0700).
- `launch_backend.py`:
  - pops every `_ENV_OVERRIDE_MAP` key plus `CRF_DISABLE_BACKGROUND_JOBS`, `CRF_STATIC_DIR` and `CRF_ENV`;
  - sets `CRF_ENV=production` (no reload, 60-minute TTL), the database, uploads and design history under the root, 127.0.0.1:8901 and the worktree's `frontend/dist`;
  - redirects `CONFIG_FILE` to the absent `/tmp/crf-c6-s4d/config.yaml` and clears the config cache before `import main`, then asserts the isolated paths and production mode;
  - background jobs stay on, so the real 300-second quick-history loop runs.
- Browser logins go through the real login form, driven by a private CDP script that prints booleans only. No secret reached a transcript, snapshot, screenshot or log (checked by value against the config file, the backend log and the evidence logs).
- Browser: chrome-headless-shell on 127.0.0.1:9222 with its own profile, and two isolated contexts:
  - admin;
  - owner, with two pages: the designer and the project info screen.
- Frontend: `frontend/dist` (built 14:43 local) was newer than every `frontend/src` file, so there was no rebuild.
- Seed: owner `s4d_owner`; project "S4d 恢复走查" (id 1); state A = form "S4d 表单" with field 身高 (`r3`); state B = state A plus field 体重 (`r5`).
- All sessions in `logs/backend.log` (loopback only):
  - `seed.py init` (`:9`, `:11`): the admin creates the owner (`POST /api/admin/users`), and the owner creates the project and state A;
  - CDP form logins for the admin page (`:29`) and the owner page (`:32`);
  - `seed.py history` (`:49`): an admin login and a read-only list call to a wrong path (`/api/admin/projects/1/quick-history`, 404). The backend suppresses 404 access lines (`_SuppressNotFoundAccessLog`, `backend/main.py:58`), so only the login appears;
  - `seed.py state-b` (`:51`): the owner adds 体重 (state B);
  - `seed.py receipts` (`:140–141`): one read-only admin read of the receipts.
- Boundaries kept:
  - 8888, systemd and the real config, database and data were not touched;
  - ports 8901 and 9222 were free before the start and closed after the stop;
  - the worktree status stayed at 150 entries (151 after this board was added) and the stash count at 1;
  - the docx sweep and the shutdown screenshot purge point at the worktree's `backend/uploads/docx_temp` (`backend/src/services/temp_paths.py:11`). The directory was absent, so 0 directories were removed. For a rerun, also redirect `DocxImportService.TEMP_DIR` and `DocxScreenshotService.BASE_DIR` as `backend/tests/conftest.py` does, because the shutdown purge `cleanup_old_caches(days=0)` (`backend/main.py:164`) removes every cache in that directory.

## Journey and Evidence

- Times are UTC; the walk ran 07:52–08:02.
- Snapshot rounds come from the real 300-second loop. Their times are read from the UI (the status card and the history rows), because the server log has no timestamps. Each round with the project logged `completed`, captured 1, busy 0, failed 0:
  - 07:41:01: the startup round, before the project existed;
  - 07:45:55: #1 = state A;
  - 07:50:50: #2 = state B;
  - 07:55:44: #4, the state after restore 1;
  - 08:00:37: #6, the state after restore 2 (time from an in-session list read).
- States: before restore 1 the design was B′, that is state B plus the 浅绿 edit of step 1. The walk went B′ → A (restore to #1) → B′ (restore to protection #3). This is the plan's "A→B→A through a protection", with the pre-restore edit included.
- Basis of each claim:
  - **F**: a saved file, which is a screenshot (`evidence/NN-*.png`), a write log (`evidence/writes-*.json`, which also holds the owner pages' toast texts), `logs/backend.log` or `config.yaml`;
  - **T**: an in-session read only (an in-page DOM read, a script printout or tool output in the session transcript), not saved as a file.

| # | Time | Step | Result and basis |
| --- | --- | --- | --- |
| 1 | 07:52:00 | Owner designer, pre-restore saved edit (身高 background 浅绿) | `PUT /api/form-fields/1/binding-profile`, If-Match `r5` → 200, `r6` (F). 已保存 and 撤回 enabled (T). |
| 2 | 07:52:28 | Admin: 预览恢复 on #1 | Target #1 (`r3 · 646a0b26…`, checksum `e13f918aee19`), about 10 minutes of validity, the per-category table (definitions and fields keep 1, delete 1) and the planned result checksum `80bcfe063f45` (F: 02). Three differences and the not-restored list (T; 02 is cut off at 差异明细). |
| 3 | — | 确认恢复… | The copy names the 10 project fields and the protection, and says other open pages keep their input but must reload (F: 03). Focus on 返回审阅 (T: `document.activeElement`). |
| 4 | 07:53:03 | 确认恢复 | One restore POST, 200 (F: `writes-admin.json`). Done: protection #3; result `r7 · 0f3424f8…`; result checksum `80bcfe063f45`, equal to the preview; request id `3529badd…` (F: 04). |
| 5 | 07:53:15, 07:54:02 | Old designer page: 撤回, twice | Each time `PUT` with If-Match `r6` → 409 `STALE_STATE`, and no later write (F). The toast from the second attempt: 撤回失败：原项目已被替换或无法验证项目身份，不能覆盖或重放旧命令；当前输入已保留，请重新载入设计 (F). The message observer started after the first attempt, so that toast was not captured. No override dialog (F: 05, taken after the first attempt). |
| 6 | 07:54:38 | Old designer page: 默认值 170, then 保存 | 409 `STALE_STATE` and the same identity toast (F). The input 170 is kept, 保存 stays enabled (greyed in 05, active in 06) and no override dialog opens (F: 06). |
| 7 | 07:55:18 | Old project-info page: 申办方 input, then 保存 | `PUT /api/projects/1/profile`, If-Match `r5` → 409 `STALE_STATE`; toast 保存失败: 项目可能已恢复或替换，未保存本次修改；请先保留输入，再重新载入最新内容 (F). The input is kept (F: 07). |
| 8 | 07:56:07 | Project info: 重新载入资料 (confirmed), re-entered input, 保存 | If-Match `"crf-design-v1:p1:0f3424f8c6ec4587bbaeddaf0f1d6f95:r7"` → 200, `r8`; 保存成功 (F). The receipt's full `resulting_revision` equals this tag (T: the `seed.py receipts` printout, `backend.log:140–141`); the receipt card in 09 shows `r7 · 0f3424f8…` (F). |
| 9 | 07:56:41–07:57:30 | Designer: 重新载入 (discard prompt, then confirm), 170, 保存 | If-Match `r8` (the same new identity) → 200, `r9`; 已保存 (F). Fields are 身高 only (state A) and the undo history is cleared (T). |
| 10 | 07:57:40 | Receipts after restore 1 | One receipt: scheduled target `e13f918aee19`, protection retained (#3), result `r7 · 0f3424f8…`, request id (T at the time; the same card is in 09, F). |
| 11 | 07:58:46 | Admin: 预览恢复 and confirm on protection #3 | One restore POST, 200 (F). Done: protection #5; result `r10 · 464d7a17…`; result checksum `b9e672ab9aab` (F: 08), equal to the preview's planned value (T; the second preview was not captured). |
| 12 | 07:59 | List and receipts | Quick rows #5, #4, #3, #2, #1. Two receipts, newest first (`r10 · 464d7a17…`, `r7 · 0f3424f8…`) (F: 09, full page). |
| 13 | 08:00:04 | Policy save (age 7 → 30 days) | `PUT /api/admin/quick-history/policy` → 200 (F: `writes-admin.json`, `backend.log:150`). Toast 保留策略已保存；运行中的自动任务从下一轮开始应用 (T). Written only to `/tmp/crf-c6-s4d/config.yaml`, which holds only `design_history.quick` and no credential value (F). |
| 14 | 08:00:38 | 读取清理预估 | One GET and no write (F: `backend.log:153`; `writes-admin.json` has nothing between the policy PUT and the DELETE). Policy 30 days; latest scheduled #6 valid; full plan and next batch delete 0 (T). |
| 15 | 08:01:20 | Delete #2 (scheduled, not referenced by any receipt) | The confirmation says the deletion is permanent, the record can no longer be viewed, compared or restored, the sequence is not reused, and records in a review cannot be deleted (F: 10). DELETE → 200, logged as `capture_seq=2 origin=scheduled` (F). Toast 快速记录 #2 已删除 and the list #6, #5, #4, #3, #1 (T). The receipts panel still showed 2 receipts, but it was not re-read from the server after the deletion (T). |
| 16 | 08:01:43–08:02:00 | Content after restore 2 (designer and project-info reloads) | Designer: 身高 (浅绿, no default) and 体重, the content of protection #3. Project info: 申办方 empty (T). |

- Evidence files in `/tmp/crf-c6-s4d/evidence/`:
  - 10 screenshots (`01`–`10`);
  - three write logs (`writes-admin.json`, `writes-owner-designer.json`, `writes-owner-info.json`). They hold the method, path, If-Match, status and error code, plus the owner pages' toast texts, and were checked to contain no credential value or token marker.
- Server log: 0 Traceback or ERROR lines. The only logged non-2xx requests are the four expected 409s; 404s are not logged (see Setup).
- Console: only the expected 409 resource errors (designer 3, project info 1, admin 0) (T).

## Findings and Dispositions

- **C6-AC12, browser half: proven for the walked paths**, on pages loaded before the restore:
  - the core designer save and undo: the 409 became `TARGET_CHANGED`, with no reviewed override, no replay, and the input kept;
  - one identity-gated management writer, the project-info save: refused, input kept;
  - a reload that carries `resulting_revision` saves normally (step 8).
  Not exercised live (automated suites only): old-ID commands, queued or in-flight commands, additive exemptions and the other identity-gated management writers.
- **No defect found.**
- **Observation.** Restore 1 kept the ID of every surviving row (保留（编号不变）, with no 按快照新建 or 改号重建 rows). So the old designer page's writes reached the revision gate (409), not an ownership 404, and the old-ID path was not exercised live.
- **Two different "设计校验值".** The UI uses this label for both the target's content checksum and the planned or result checksum. They are different hashes: the result is `logical_result_hash`, bound to `RESTORE_CONTRACT_VERSION` (`backend/src/services/design_restore_plan.py:497–500`). So a correct round trip never shows equal values: target #1 `e13f918aee19` against result `80bcfe063f45`. This is not a defect. Backlog: distinct wording in a later UI-copy pass, and one explanatory line in the S5 docs.
- **a11y after settle (S4c-2b backlog): not observed live.** Both authorized restores were used for the journey, and focus after the POST was not recorded. A third restore would exceed the approved scope. The item stays in the backlog as a follow-up outside S4 acceptance.

## Not Run / Limits

- The Vite dev server (deviation above).
- Old-ID commands, because restore 1 kept every surviving ID. Queued or in-flight commands, additive-exemption writes and the other identity-gated management writers. All of these are covered only by the RWG and S4 automated suites.
- A non-empty cleanup plan: the approved policy change loosened the rule and the size rule was off.
- Agent proposals: none existed (0 retired).
- Other browsers, a screen reader and mobile layouts.
- Rows or parts marked T rest on in-session reads only.
- No code changed, so no test suites were rerun for S4d.

## Cleanup

- Done: the throwaway backend (PID 2505717) and browser (PID 2505720) stopped, ports closed.
- Kept in `/tmp/crf-c6-s4d/`:
  - the latest test database `crf.db` with `-wal`/`-shm`;
  - the evidence and the scripts;
  - `chrome-profile/`. Its localStorage may still hold the two pages' session tokens, which expire 60 minutes after issue. They are signed with the trashed secret, and the backend is stopped.
- Earlier test databases, by the human's AskUserQuestion choice "旧走查库+测试遗留库（推荐）": moved to the trash with `gio trash` (recoverable from `~/.local/share/Trash`, one `.trashinfo` per file):
  - `/tmp/crf-c3-checks-B5RtRh/browser.db` with `-wal`/`-shm` (3 files, 1.1 MB, the C3 browser walk);
  - 523 leaked pytest `tempfile` databases `/tmp/tmp*.db` (67 MB, 11-27 to 12-04). This includes the 313 files that `research/f2-retest-progress.md:237` left awaiting a separate confirmation.
  - Precheck before the move: regular files only, no links, own user, none open by any process, count and dates as listed.
- The private credentials file `credentials.private.json` was moved to the trash as well (choice "移到回收站（推荐）").
- Left in place on purpose:
  - the C6 probe databases (`crf-c6-d8-spike`, `crf-c6-dbstat-probe`, `crf-c6-xfer-probe`), cited as evidence in `s3b-plan.md`, `f2-retest-progress.md` and `export-root-cause-progress.md`;
  - the newest F2 evidence root `/tmp/crf-c6-f2-u77e6ulr`, kept on purpose by the earlier F2 cleanup (`research/f2-retest-progress.md:231`). Correction: the AskUserQuestion text labelled it "M4", which is wrong. M4 is the pending human decision on the roughly 2.9 GB hard delete that takes about 5 s. The directory was not touched either way;
  - pytest's own `/tmp/pytest-of-decade` (pytest keeps the last 3 runs);
  - the `/tmp/crf-c6-s4c2b-*` artifacts, cited as evidence in `research/s4c2b-progress.md`, until the commit.
- Record backups for this acceptance: `/tmp/crf-c6-s4d-bak/` (`task.json`, `s4-plan.md`, `session.log`), hashes in `/tmp/crf-c6-s4d-bak.sha256`.

## Review

- **Opus evidence check (read-only, 2026-12-05).** It found no CRITICAL or HIGH issue, 2 MEDIUM, 6 LOW (numbered 2–5, 8 and 9), 1 non-blocking point and optional items. It verified the isolation and the secret hygiene as sound. No-write was verified: the only worktree change after its start is this board, written by the lead, and nothing in `/tmp/crf-c6-s4d` was modified.

| # | Severity | Finding | Verification | Disposition |
| --- | --- | --- | --- | --- |
| 1 | MEDIUM | Steps 9 and 13 (now 16) asserted content with no saved artifact; the table was not in time order | Confirmed | Fixed: basis markers, both steps marked T, table in time order |
| 2 | LOW | "Receipts unchanged" after the deletion was never re-read | Confirmed: no receipts GET after `backend.log:156` | Fixed: wording |
| 3 | LOW | Round header: the startup round captured nothing, and the log has no timestamps | Confirmed | Fixed: header |
| 4 | LOW | Several claims have no saved artifact | Confirmed | Fixed: per-claim basis |
| 5 | LOW | Script sessions were not listed; the `:49` login was unexplained | Confirmed: `:49` is `seed.py history`, whose 404 is suppressed (`backend/main.py:58`) | Fixed: Setup lists every session |
| 6 | MEDIUM | AC12 was stated more broadly than the walk covered | Confirmed | Fixed: scope narrowed, old-ID path added to Not Run, observation corrected, B′→A→B′ noted |
| 7 | Non-blocking | Only a zero-deletion cleanup plan was shown | Confirmed | Recorded in Not Run |
| 8 | LOW | The docx and screenshot cleanup paths stay outside the root | Confirmed (`temp_paths.py:11`, `main.py:164`) | Recorded as a rerun requirement; no effect here because the directory was absent |
| 9 | LOW | The kept list omitted the credentials file and `chrome-profile/` | Partly: the credentials file was already in the trash by the human's choice (the reviewer read an earlier board); `chrome-profile/` confirmed | Fixed: `chrome-profile/` listed with the token note |
| Opt. | — | The two 设计校验值 hashes differ by design | Confirmed (`design_restore_plan.py:497–500`) | Noted in Findings; UI-copy and S5-docs backlog |
| Opt. | — | Future walks should save DOM text for every asserted state and start the message logger before the first post-restore action | — | Adopted for future walks |

- The post-review revision of this board is self-reviewed, not re-reviewed.

## Acceptance

- **Accepted 2026-12-05.**
  - The planned S4d journey is fully covered, and the Opus check agrees.
  - The C6-AC12 browser half is proven for the walked paths; the remaining paths rest on the automated suites.
  - No defect was found.
- Next: S5 (README and docs sync).
