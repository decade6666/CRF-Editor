# Final Audit Triage — Current Acceptance BLOCKED

Main full and fresh independent test/coverage/build/lint gates PASS. Both final audits returned consequential findings; main independently inspected their source paths and confirms6logical defect groups **by static code-chain/library evidence**, not runtime fault reproduction. No production code edits or new tests were run for these findings; current scope permits tests only and additional round3has no automatic successor. Do not declare C7 complete/deployable merely because suites pass.

## A1 — HIGH: Existing FIFO manifest can block package reads/startup

- Source: `backend/src/services/system_backup_reader.py:517–529` lstat reads only size then calls `read_file_verified`; `system_backup_storage.py:421–426` calls blocking `os.open(O_RDONLY)` before fstat rejects nonregular/multilink entries. A static FIFO manifest has a small size and blocks before the descriptor type check.
- Publication reconciliation separately uses size-only lstat then `Path.read_bytes()` at `system_backup_service.py:904–911`, also opening FIFO before rejection. `background_jobs.py:239` calls host.start synchronously; `system_backup_worker.py:105–112,127–171` synchronously reconciles publishing runs, so that manifest can hold startup. No same-UID concurrent-tampering race is needed; static nonregular refusal is inside the accepted boundary.
- Minimal proposed scope: fail-fast regular/single-link manifest validation in reader and reconciliation before open; retain descriptor verification/nonblocking-safe opening where appropriate; synthetic bounded subprocess FIFO regressions for both entry points plus normal/linked manifest cases. No real source/backup data.
- Status: CONFIRMED static; runtime reproduction NOT RUN. Must resolve before technical closure.

## A2 — MEDIUM: Valid >2GiB member cannot be streamed to ZIP

- Source: `system_backup_admin.py:465–474` creates ZIP_STORED then `archive.open(entry.logical_name, 'w')` without known size/ZIP64 request. C7permits8GiB DB images.
- Main checked the **actual existing Python3.10.21** zipfile implementation (not reviewer's Python3.12reference): ZIP64_LIMIT2147483647; `_open_to_write` chooses ZIP64 from force flag or initial ZipInfo.file_size, and `_ZipWriteFile.close` rejects an oversized member if ZIP64wasn't selected. Filename-only new members start without actual size.
- Official Python3.10docs retrieved via Context7 (served3.10.22nearest) explicitly require `force_zip64=True` when unknown writing size may exceed2GiB, or accurately populated ZipInfo.file_size.
- Minimal proposed scope: enable ZIP64 for streamed members or provide trusted manifest member size; small real-ZIP reduced-threshold regression, ordinary successful transport and cleanup/failure regressions. No multi-GiB production-scale claim.
- Status: CONFIRMED static+installed-library/docs; runtime reduced-threshold reproduction NOT RUN.

## A3 — MEDIUM: Positive reconciled residuals vanish from status

- Source: `_remove_set` tombstones/removes catalog first (`system_backup_retention.py:721–730`), records positive remaining bytes after unlink failure via `control.reconcile_tombstone`. `system_backup_control.py:779–790` `pending_tombstones` selects ONLY residual_bytes IS NULL; `_storage_summary` at `system_backup_admin.py:145–149` counts only those pending IDs. A positive known residual is absent from catalog AND pending set, so status shows0residual despite files remaining.
- Minimal proposed scope: expose/count known positive residuals alongside unknown pending tombstones in status, without confusing retry/reconciliation semantics or double counting. Synthetic failed-unlink→reconciled-positive→status regression and zero/unknown boundaries.
- Status: CONFIRMED static; runtime failure-chain reproduction NOT RUN.

## B1 — MEDIUM: Status404for uncataloged publishing/failure set IDs

Main verified `system_backup_service.py:831–843`: set_id is stored on entering publishing, then errors transitionfailed/interrupted without clearing it. `system_backup_admin.py:205–206` invokes raising `_descriptor` for active/last set IDs; `:117–121`404s on missing catalog. `routers/system_backups.py:379–383` already handles missing descriptor optionally for get_run, confirming intended nonfatal projection. Inflight publication or failure before registration leaves status404instead of actual run/failure/storage/policy view; frontend Promise.all also loses policy. Minimal optional lookup, preserve run provenance/status/error and unknown/unavailable set capability. CONFIRMED static; runtime injection regression NOT RUN.

## B2 — MEDIUM/LOW: Cleanup/delete hides partial/no-op/warnings and retains deleted selection

Main verified `system_backup_retention.py:818–835,855–862` can return200with no removals/cleanup_completefalse/warnings or positive residuals. `useSystemBackups.js:1008–1011,1044–1046` validates shape then unconditionally announces success. `SystemBackupsPanel.vue:235–242,260–267` omits existing warning arrays. `loadSets:585` only selects anew if current selection is null, while deleteSet does not clear confirmed deleted set/project/record/comparison. This creates false deletion feedback and stale follow-up404s. Definitive protected409also goes through generic unconfirmed wording. Grouped minimal fix: truthful complete/partial/no-op/residual/warning/refusal feedback and confirmed-removed selection cleanup, without auto mutating retry or changed DTO. CONFIRMED static; mounted regressions NOT RUN.

## B3 — MEDIUM: Per-row view/download uses another selected set

Main inspected full table: `SystemBackupsPanel.vue:273–299` has no row-click selection handler; only explicit选择集合callsopenSet(row.id). Row-specific查看项目/下载buttons at295–296callselected-setmethods without rowID. `useSystemBackups.js:585` auto-selects first set; loadSetProjects627anddownloadFullSet818readselectedSet.id. WithAselected, rowBbuttons act onA. This is not rescued by bubbling selection. Recommended minimal correction: disable those two actions on unselected rows with accessible choose-first state, retaining explicit选择集合and synchronous pickeruseractivation; test2settargetbinding. CONFIRMED static; browser/mount scenario NOT RUN.

## Review / Authorization Boundary

Both final read-only audits are complete. Main statically confirmed A1–A3andB1–B3groups; no fault reproduction/new source edits yet. Automated gatesPASSbut final technical acceptanceBLOCKED. A sequential narrowly scoped product-remediation plan is in product-remediation-plan.md; a fresh document-only planreview is running before user approval. No new product writer or automatic round4authorized. ReviewBunconfirmed observations (out-of-order record ticket/manual marker/workerwarnings) remain observations, not silently added fixes. No new permission is inferred from reviewer recommendations.

Requested identities: A session-default, B Fable; worker model self-reports do not independently verify exposed identities/diversity. A reviewed fiveC7Bandit candidates without another confirmed issue; scanner remains completed with findings, not cleanPASS. Main had loaded security-review and stops product edits at the new scope boundary. No new source writer, diagnostic run, commit/merge/push/deploy/data/cleanup authority is inferred from either audit.
