# DRAFT / NOT PUBLISHED / NOT ACCEPTED / F still open

Snapshot: 2026-12-22, `task/system-backup-recovery-exec` at `e32c466` **plus the uncommitted execution tree**, not a released feature. Task preparation only. No operation or access is granted by this document. Recheck every statement at F against accepted B-final/E behavior. The intended readers of the two sections below are on-call operators, not application users.

## 中文草稿：服务返回维护提示时怎么办

**先暂停操作，保留现场。** 不要重复提交回档、刷新有未保存内容的编辑页或按普通升级、备份、重启流程处理。记录发现时间（含时区）、应用版本、已经可见的 HTTP 状态或公开提示，以及是否可能同时启动了第二个实例。页面可能只显示“暂时无法进入”，不显示代码。不要为取证重发请求。

**如果编辑页还开着，请保留该页，暂停保存、切换项目和刷新。** 即使仍能看到输入或“数据已刷新”，也不能据此判断草稿已保存、全部内容已更新或维护已结束。不要拿保存按钮测试服务是否恢复。

| 你能看到什么 | 能判断什么 | 下一步 |
| --- | --- | --- |
| HTTP 503，代码 `recovery_blocked` | 系统无法确认是否可以安全提供服务。也可能是启动检查未通过或另一实例占用运行锁；不能据此判断发生过回档、数据已损坏或回滚已经完成。 | 保持服务和文件原状，交由系统负责人判断。登录、首页和下载也可能只返回这条提示。 |
| HTTP 503，代码 `recovery_in_progress` | 只表示处于维护窗口，不说明哪次请求已成功。 | 等待服务恢复；不要重复提交。此状态是目标设计，当前执行版本尚未接通回档入口。 |
| 其他 503、连接中断或未收到确认响应 | 无法判断回档结果；也可能是其他服务不可用。 | 将结果记作“未确认”，不要据此宣布失败、退出登录或重发。记录已有的安全请求编号（如有），不要记录确认凭据。 |

**只保留，不打开或改动。** 以下位置用于说明证据归属，不是操作指令。请保留业务数据库及其配套文件、上传与历史原件目录、数据库同级的安装标记 `.crf-recovery-installation.json` 和运行锁 `crf-recovery-lifecycle.lock`、完整备份根目录中的 `control.sqlite3` 及其配套文件、该根目录下的 `recovery/`，以及各数据目录或数据库旁名称含 `.crf-recovery-` 的文件和目录。不要删除锁、重置标记、覆盖数据库、改写日志或清理暂存、保护和旧版本文件。不要用数据库浏览器打开控制库；即使只想查看，也可能改动配套文件。

**请求单独授权的诊断。** 把上述非敏感现象交给系统负责人，说明最后一次已知正常时间，并请求明确诊断范围、负责人和可访问的证据。不要附配置、环境变量、口令、令牌、数据库、备份内容、整段日志或含个人信息的截图。诊断不等于授权修复。首版仅面向当前状态完好、可建立保护副本的在线安装；不提供离线修复，不能保证对损坏、无法启动或终止阻塞的安装自行恢复。

## English draft: Responding to a maintenance message

**Pause operations and preserve the current state.** Do not submit recovery again, refresh an editor with unsaved changes, or follow the routine upgrade, backup or restart procedure. Record the observation time and time zone, application version, any HTTP status or public message already visible, and whether a second instance may have started. The page may show only “暂时无法进入” (temporarily unavailable) without a code. Do not resend a request to collect evidence.

**If the editor is open, keep it open. Pause saves, project changes and refreshes.** Visible input or a “数据已刷新” (data refreshed) message does not establish that a draft was saved, all data was updated or maintenance ended. Do not test availability by clicking Save.

| Observation | What it means | Next step |
| --- | --- | --- |
| HTTP 503, `recovery_blocked` | The application cannot establish that service is safe. A failed startup check or a second instance holding the lock can also cause this. It proves neither that recovery ran nor that data is damaged or rollback finished. | Leave service and files unchanged. Escalate to the system owner. Login, the home page and downloads may return only this message. |
| HTTP 503, `recovery_in_progress` | Maintenance is in progress, not proof that a particular request succeeded. | Wait for service to return; do not resubmit. This state is part of the design. The recovery entry point is not connected in this execution snapshot. |
| Other 503, disconnect or missing confirmation response | The outcome is unknown; another service may be unavailable. | Record an unconfirmed outcome. Do not infer failure, sign out on that basis or resend the request. Note an existing safe request ID if available, never a confirmation credential. |

**Preserve only; do not open or change these locations.** Keep the business database and companion files, uploads and original-history directories, the installation marker `.crf-recovery-installation.json` and lifecycle lock `crf-recovery-lifecycle.lock` beside the database, `control.sqlite3` and its companions in the full-backup root, `recovery/` under that root, and any siblings of the database or data directories containing `.crf-recovery-` in their names. Do not remove locks, reset markers, overwrite databases, edit journals or clean up staged, protected or previous generations. Do not open the control database in a database viewer; inspection alone may alter companion files.

**Request separately authorized diagnosis.** Send only the non-sensitive observations above and the last known good time to the system owner. Request a named responder, diagnostic scope and permitted evidence. Do not attach configuration, environment variables, passwords, tokens, databases, backup contents, raw logs or screenshots containing personal data. Diagnosis is not permission to repair. This first release is limited to an online installation with a coherent current state that can be protected; it offers no offline repair and cannot guarantee self-recovery of a damaged, unbootable or terminally blocked installation.

## F publication gates — not operator instructions

| Claim | Evidence in this working tree / remaining requirement |
| --- | --- |
| Generic maintenance replies have two public codes and no detailed phase, plus `no-store`; startup rejection uses `recovery_blocked`. | `backend/src/services/system_maintenance.py:44-45,991-1016`; `system_recovery_bootstrap.py:744-779,908-914`; `backend/tests/test_system_recovery_lifecycle_bootstrap.py:1085-1135`. A different 503 exists at `backend/src/dependencies.py:19-20`. No promise that logs disclose the reason. |
| Evidence names and locations (not an instruction to inspect customer files). | `system_recovery_generation.py:73,128`; `system_recovery_bootstrap.py:34,197`; `system_backup_control.py:293`; `system_recovery_storage.py:190,867`; `system_maintenance.py:2172`. Confirm actual deployment layout at publication without reading private values. |
| Design only: distinguish retryable `rollback_pending_restart` from terminal `blocked`. | `../design.md` §8: maximum two durable rollback attempts per request across boots, one per process, 600 seconds each. A restart is not an authorization, a harmless probe or a reset. Neither public 503 code identifies remaining attempts. Current `backend/main.py:145` passes no resume callbacks; `system_recovery_bootstrap.py:810-811` refuses incomplete recovery without both. Do not publish restart advice or claim automatic retry. F must verify the accepted state names and exhaustion behavior with isolated crash evidence and explain the distinction in both languages. |
| Loaded startup UI and an already-open editor are distinct. | [E0 gate](E0-startup-gate.md) and [E09 synthetic failures](E-host-acceptance-matrix.md). Recheck final E response handling and draft warnings. Do not imply the startup hold protects an existing editor. |
| Restart safety must be established at each durable boundary. | [First-install child exits](F-prep-restart-evidence.md) cover neither live recovery nor safe restart of a blocked installation. |
| Design only: fresh current administrator can check an external outcome after readiness, without retrying the operation. | `../design.md` §§5, 6, 11. No current recovery panel or detailed outcome path promised. Verify E and B-final first. |

At F, insert matching notices before routine operations in both READMEs. Reconcile the C7 limitations (line 373), daily operations (440), upgrade (488), backup (499–503) and uninstall (507) so routine procedures are never taken as blocked-state instructions. Check headings again, synchronize the approved module/index/spec references, validate bilingual parity and the existing documentation tests. No README, executable, deployment or configuration change in this draft.
