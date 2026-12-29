# 交付验收证据矩阵（P-AC1–P-AC16）

> **版本与状态：2026-12-29，C5 集成验证分支 `task/versioned-delivery-c5`，集成基线 `bbbb488`；父任务规划基线 `acdff49`。** 本文件只索引历史证据与限制，不把历史关闭、行政接受或自动测试直接标作本轮实测通过。本轮实测由 lead 单独记录于 [browser-results.md](../../11-15-browser-delivery-regression/research/browser-results.md)；场景编号 B1–B16、H2.1–H2.7 的定义见 [acceptance-checklist.md](../../11-15-browser-delivery-regression/acceptance-checklist.md)。
>
> 状态用语：**历史完成**｜**历史部分**｜**行政接受（带限制）**｜**本轮局部实测（整体验收 BLOCKED）**。原始/历史结论指各任务关闭或验收当时记录；最后一列只摘要本轮证据，具体通过与缺口以实测记录为准。

## 1. 任务树证据索引（9 子任务 + 7 孙任务）

按各目录 `task.json` 的 `parent` 字段核对（含 `archive/`）。父任务 `task.json.children` 当前只列 5 个节点，但 C1–C4 归档记录的 `parent` 仍指向父任务，故按父链计入 9 个子任务；C6 下 1 个、C7 下 6 个孙任务。相关但 `parent=null` 的后续任务不计入上述 16 个节点：`archive/2026-11/11-16-edit-conflict-followups`（completed 2026-11-19，`215a744`，处理 C4 同范围覆盖与审阅遗留，不追溯关闭原始 C4 验收限制）及 `archive/2026-11/11-19-codelist-followups`（completed，接收 C4 后续遗留）。

| 节点 | 目录（相对 `.trellis/tasks/`） | 父任务 | 状态/完成日 | 提交/归档 | 关键证据 | 原始结论与限制 |
| --- | --- | --- | --- | --- | --- | --- |
| C1 | `archive/2026-11/11-15-form-domain-authoring` | `11-15-crf-versioned-delivery` | completed 2026-11-15 | `c4ce7e2` | [prd](../../archive/2026-11/11-15-form-domain-authoring/prd.md)、[implement](../../archive/2026-11/11-15-form-domain-authoring/implement.md) | 域字段保存/清空/取消/脏状态及标注预览导出已验收；组件行覆盖 81.41%，其余指标未全达 80%；隔离 DevTools 1440/390 已验证；未含 Word/WPS GUI、`/crf/`、真实数据、C4/C5 集成回归。 |
| C4 | `archive/2026-11/11-15-edit-conflict-guard` | `11-15-crf-versioned-delivery` | completed 2026-11-16 | `b6c4a8f` | [prd](../../archive/2026-11/11-15-edit-conflict-guard/prd.md)、[implement](../../archive/2026-11/11-15-edit-conflict-guard/implement.md) | 19 条核心版本前置、审阅覆盖、原子撤销；原始 C4-AC6 全前端 statements 79.74%/branches 70.89% 未达 80%；默认并行 `npm test` 超时等遗留转 `11-16-edit-conflict-followups`（completed 2026-11-19，`215a744`，同范围覆盖 ≥80% 并修复部分审阅问题），但原始 C4 验收限制不追溯关闭；隔离浏览器验收已做，DevTools 集成证据仍由 C5 提供。 |
| C2 | `archive/2026-11/11-15-design-baselines` | `11-15-crf-versioned-delivery` | completed 2026-11-28 | `6a9be801` | [prd](../../archive/2026-11/11-15-design-baselines/prd.md)、[verification](../../archive/2026-11/11-15-design-baselines/verification.md)、[current-checkpoint](../../archive/2026-11/11-15-design-baselines/current-checkpoint.md) | 冻结双原件/私有历史/只读管理台；Linux 真实登录与严格 Word 对照、Windows 原子启动通过，缺失能力保留 501；普通 GUI/Word/WPS/macOS/C5 未推断。 |
| C3 | `archive/2026-11/11-15-baseline-diff-report` | `11-15-crf-versioned-delivery` | completed 2026-11-28 | `9e5ff632` | [prd](../../archive/2026-11/11-15-baseline-diff-report/prd.md)、[verification](../../archive/2026-11/11-15-baseline-diff-report/verification.md) | 同项目能力感知差异与 Word 摘要；XSD 校验器环境阻塞 NOT RUN；Word/WPS 视觉、Windows/macOS、极端规模、生产未测；重复标题属后续待办。 |
| C6 | `11-15-periodic-design-snapshots` | `11-15-crf-versioned-delivery` | completed 2026-12-12（行政关闭） | commit null | [prd](../../11-15-periodic-design-snapshots/prd.md)、[c6-evidence-matrix](../../11-15-periodic-design-snapshots/research/c6-evidence-matrix.md)、[s5-progress](../../11-15-periodic-design-snapshots/research/s5-progress.md)、[h2-completion](../../11-15-periodic-design-snapshots/research/h2-completion.md) | S5 局部关闭（2026-12-05，4149 passed/92.7318%）；H1/H2 已实现并自动验证（2026-12-12，4315 passed、覆盖 15719/16913 等）；H3/H4 未实施、H5 未闭合；M4、SEC-M1/L1/L2、R10b/AC11b、R1/AC1a 文件观察、export-H1、guest-only F2 等保留；浏览器延期，统一验收转 C5 B9–B12/B15 与 H2.1–H2.7。 |
| C7 | `archive/2026-12/11-15-system-full-backups` | `11-15-crf-versioned-delivery` | completed 2026-12-15 | `efba6ab` | [prd](../../archive/2026-12/11-15-system-full-backups/prd.md)、6 个孙任务记录 | 原始技术失败与两轮修复失败保留；经信任私有目录边界与 6 切片接力后完成行政/范围关闭；C5 B13/B14/B15 延后，后续限制见 `12-16-c7-followups`。 |
| C7-F | `archive/2026-12/12-16-c7-followups` | `11-15-crf-versioned-delivery` | completed 2026-12-16 | `6d733ba` | [verification](../../archive/2026-12/12-16-c7-followups/verification.md)、[c8-handoff](../../archive/2026-12/12-16-c7-followups/c8-handoff.md) | 全量后端 4938 passed，但即时 pre-product 覆盖率不下降 FAIL（总 93.428%<93.506%，src 93.521%<93.600%）；前端 1284 node+1750 组件；窄浏览器 13 PASS（0 活跃项目、合成接收端）；旧对比回调切换 set/project 后发布 stale 结果未修，用户披露接受交 C8；Bandit 48 MEDIUM/30 LOW；post-product 新 T/两终审 NOT RUN。 |
| C8 | `archive/2026-12/11-15-system-backup-recovery` | `11-15-crf-versioned-delivery` | completed 2026-12-28 | commit null | [prd](../../archive/2026-12/11-15-system-backup-recovery/prd.md)、[execution-state](../../archive/2026-12/11-15-system-backup-recovery/research/execution-state.md)、[E-main-gate](../../archive/2026-12/11-15-system-backup-recovery/research/E-main-gate.md)、[F-main-gate](../../archive/2026-12/11-15-system-backup-recovery/research/F-main-gate.md) | 自动范围 gate round 6（`final6`）接受：7881 passed、覆盖总 94.13%/src 94.19%；2026-12-28 真实浏览器 B16 在抛弃实例 PASS（11/11 组，9 次恢复+主会话 1 次）；未验证：真实 systemd 重启循环、Windows/UNC、桌面构建、新面板文字浏览器运行、真实断电、大数据、独立磁盘、删除错误、`recovery_blocked`、其他浏览器；早期 [B-final-crash-evidence](../../archive/2026-12/11-15-system-backup-recovery/research/B-final-crash-evidence.md) 永久阻塞为修复前历史证据。 |
| C5 | `11-15-browser-delivery-regression` | `11-15-crf-versioned-delivery` | in_progress | 分支 `task/versioned-delivery-c5` | [prd](../../11-15-browser-delivery-regression/prd.md)、[design](../../11-15-browser-delivery-regression/design.md)、[implement](../../11-15-browser-delivery-regression/implement.md)、[acceptance-checklist.md](../../11-15-browser-delivery-regression/acceptance-checklist.md)、[browser-results.md](../../11-15-browser-delivery-regression/research/browser-results.md) | 本轮集成验收；桌面/390px/`/crf/`、B1–B16、H2.1–H2.7；历史证据不代替本轮运行结论。 |

### 孙任务（7 个）

| 节点 | 目录（相对 `.trellis/tasks/`） | 父任务 | 状态/完成日 | 提交/归档 | 关键证据 | 原始结论与限制 |
| --- | --- | --- | --- | --- | --- | --- |
| RWG | `archive/2026-12/11-29-restore-write-guard` | `11-15-periodic-design-snapshots` | completed 2026-12-12 | `dcad024`（本地集成 `d306e43`/`dcccf4f`） | [prd](../../archive/2026-12/11-29-restore-write-guard/prd.md)、[verification](../../archive/2026-12/11-29-restore-write-guard/verification.md)、[integration](../../archive/2026-12/11-29-restore-write-guard/integration.md)、[import-verification](../../archive/2026-12/11-29-restore-write-guard/import-verification.md) | 67=19 核心+26 身份敏感+22 豁免；后端 2944 passed/91.1163%，前端 v5 node 1150/组件 1163；import race 2 RED 经最小 IMMEDIATE 修复；浏览器/Sortable/桌面/真实恢复/外部调用方清单/生产锁时长未验证。 |
| C7A | `archive/2026-12/12-13-c7-control-storage` | `11-15-system-full-backups` | completed 2026-12-15 | 分支 `task/system-full-backups` | [prd](../../archive/2026-12/12-13-c7-control-storage/prd.md) | 私有控制库/根目录/封闭清单与边界；同 UID 间隙篡改保留为历史 out-of-scope FAIL；无生产/Git 权限。 |
| C7B | `archive/2026-12/12-13-c7-managed-file-guard` | `11-15-system-full-backups` | completed 2026-12-15 | 分支 `task/system-full-backups` | [prd](../../archive/2026-12/12-13-c7-managed-file-guard/prd.md) | 窄删除保护与排他创建、Logo/原件删除路径清单；2s 等待与 cleanup-incomplete 诚实报告；无捕获/控制/后台/界面写入。 |
| C7C | `archive/2026-12/12-13-c7-capture-render` | `11-15-system-full-backups` | completed 2026-12-15 | 分支 `task/system-full-backups` | [prd](../../archive/2026-12/12-13-c7-capture-render/prd.md) | 一致 DB/文件捕获、全项目双 Word、封存与纯包读取；初始 C 失败保留并经 round6 修正；未生产/浏览器。 |
| C7D | `archive/2026-12/12-13-c7-jobs-api` | `11-15-system-full-backups` | completed 2026-12-15 | 分支 `task/system-full-backups` | [prd](../../archive/2026-12/12-13-c7-jobs-api/prd.md) | 调度/重试/保留/管理员 API/后台与传输；DST/时区/时钟/重启/重叠测试；C8 恢复/auth 不在内。 |
| C7E | `archive/2026-12/12-13-c7-admin-ui` | `11-15-system-full-backups` | completed 2026-12-15 | 分支 `task/system-full-backups` | [prd](../../archive/2026-12/12-13-c7-admin-ui/prd.md) | 全局管理员备份面板/组合函数/流式传输与宿主接线；真实 picker/浏览器延后 C5。 |
| C7F | `archive/2026-12/12-13-c7-integration-docs` | `11-15-system-full-backups` | completed 2026-12-15 | 分支 `task/system-full-backups` | [prd](../../archive/2026-12/12-13-c7-integration-docs/prd.md) | 集成合同测试与文档/spec/index 同步；F 自身测试暂定，最终独立 T/主会话/终审因 followup 停止未运行。 |

## 2. P-AC1–P-AC16 矩阵

| ID | 判据摘要（要求） | 历史来源与关键证据 | 原始/历史结论与限制（带日期） | C5 交叉 | 本轮现状 |
| --- | --- | --- | --- | --- | --- |
| P-AC1 | 每条需求有独立负责 AC、显式依赖与已验证上下文（R1–R19） | 父 [prd](../prd.md)、[design](../design.md)、[implement](../implement.md)、[evidence](evidence.md)；上表 16 个任务节点 | 规划收敛为自审（`acdff49`，非独立审查），九任务官方 validate 18 manifests/56 entries；后续各子任务关闭记录见上表；父任务仍 `planning`，无自动验收。 | B1–B16、H2.1–H2.7（清单字段） | 任务树 9 子 + 7 孙及上下文已核对；不自动关闭。 |
| P-AC2 | 正式快照完整/一致，在线设计仍可编辑，私有安全且兼容标识/遗留数据（R1、R7） | C2 [verification](../../archive/2026-11/11-15-design-baselines/verification.md)；C7/C7C [prd](../../archive/2026-12/12-13-c7-capture-render/prd.md) | C2 范围内验收（2026-11-28）：完整图/未放置/遗留/OID/私有隔离；C7 每次捕获全活跃项目新双原件；C2 普通 GUI/Word/WPS/macOS 未推断，C7 后续限制见 P-AC4/P-AC7/P-AC12。 | B2、B3 | 双原件、旧预览拒绝与在线编辑通过；非原生桌面验收。 |
| P-AC3 | 双原件与冻结状态一致，后续编辑/下载保持校验值；失败不成为完整对（R3） | C2 verification；C7C prd；C7 followups verification；C8 F-main-gate | C2 双原件/校验值/失败语义验收，Linux 真实登录严格 Word 对照、Windows 原子启动及缺失能力 501；C5 真实下载/Word 视觉独立；C7 B13 延后。 | B2、B3、B13 | 新旧原件实际下载、文件校验通过。 |
| P-AC4 | 管理 UI/Word 对配对、数量、方向、过滤一致，披露弱身份/未捕获布局，覆盖 quick/formal/group 输入（R2、R12） | C3 [verification](../../archive/2026-11/11-15-baseline-diff-report/verification.md)；C6 [c6-evidence-matrix](../../11-15-periodic-design-snapshots/research/c6-evidence-matrix.md)；C7-F [verification](../../archive/2026-12/12-16-c7-followups/verification.md) | C3 范围内验收（2026-11-28）；C6 混合 quick/formal 经组合读取器且 quick 侧无 Word 报告；C7-F 交接时旧比较回调会在切换集合或项目后回写，当时披露接受交 C8，非技术 PASS；C3 XSD NOT RUN、重复标题待办保留。 | B4、B11 | 正式、混合和集合内正常配对通过；[B4 专项](../../11-15-browser-delivery-regression/research/browser-results.md#b4-修复后复测)修复集合内迟到比较，切换、往返与集合内正反向 Word 摘要复测通过。未重跑在线正式/快速比较。 |
| P-AC5 | 空白/混合大小写/遗留 domain 在保存、重开、取消、脏状态、设计器/访视/Word 一致（R4） | C1 [prd](../../archive/2026-11/11-15-form-domain-authoring/prd.md)、[implement](../../archive/2026-11/11-15-form-domain-authoring/implement.md) | C1 完成（2026-11-15）：隔离 DevTools 1440/390、保存/清空/取消/离线保留输入/脏状态、设计器/访视 aCRF 一致、eCRF 零标注；目标表单 parity 通过、整项目 parity 初次失败保留；未测 Word/WPS GUI、`/crf/`、真实数据。 | B1 | 混合大小写、清空、取消、标注重开通过；旧值全范围未测。 |
| P-AC6 | 真实并发过期原子拒绝、保留输入、取消/审阅覆盖/第三写再冲突/正确撤销，Agent 契约不破（R5、R11） | C4 [prd](../../archive/2026-11/11-15-edit-conflict-guard/prd.md)、[implement](../../archive/2026-11/11-15-edit-conflict-guard/implement.md)；后续 `archive/2026-11/11-16-edit-conflict-followups` | C4 完成（2026-11-16）：真实双连接、Agent 指纹/回放保持；隔离浏览器验收发现自身顺序写误审阅并以 own-write chain 修复；原始 AC6 全前端 statements/branches 未达 80%，默认并行 `npm test` 超时等遗留由 2026-11-19 followup（`215a744`）处理同范围覆盖/部分审阅问题，但原始验收限制不追溯关闭；仅失效写需一次审阅为已记录限制。 | B5、B6 | 两套冲突复现、再次冲突、覆盖及撤回/重做通过。 |
| P-AC7 | 产品交换排除历史，全量备份保留恢复私有状态，项目清除不能毁坏不可变系统集，文件/历史生命周期失败保留可用记录（R7、R9、R10） | C2 verification；C6 c6-evidence-matrix（R5b/AC9a–c）；C7 [prd](../../archive/2026-12/11-15-system-full-backups/prd.md)；C7-F [c8-handoff](../../archive/2026-12/12-16-c7-followups/c8-handoff.md) | C2/C6 交换/清除自动测试已证明；C6 export-H1 已知限制（手工 ANALYZE 后 400、UNC/生成列回退 500）；C7 全量镜像保留私有状态、保留集独立于 live purge；C7-F 残留字节/状态修复，C8 交接保留既有 schema；实际删除/清除见 B7。 | B7 | 整对删除、项目清除后读取整套历史通过；非全部交换路径实测。 |
| P-AC8 | DevTools 桌面/390px/子路径及实际测试/构建/lint/parity/安全证据或明确阻塞；覆盖率 ≥80% 且不下降（R6、R7） | 各子任务验证文档；C6 h2-completion；RWG verification；C7-F verification；C8 F-main-gate；C5 [implement](../../11-15-browser-delivery-regression/implement.md) | 历史结论混合：C1 行覆盖 81.41%（其余指标低于 80%）；C4 原始全前端覆盖未达标（followup 2026-11-19 同范围覆盖 ≥80%）；C6 H2 覆盖 ≥80% 且不降；RWG 2944/91.1163%；C7-F 即时 pre-product 覆盖不下降 FAIL（已接受限制）、Bandit 48M/30L；C8 final6 7881 passed/94.13% 与 94.19%；Bandit 在 RWG 等环境缺失未跑。 | B1–B16（全）；H2.1–H2.7 | BLOCKED：B8 初测预览少 1 行 2 格，修复后组件级严格比对通过，未重跑完整流程；Ruff F 失败（541 项）；原生整包保存和 Bandit 阻塞。 |
| P-AC9 | PRD 无损收敛/最终产物审查；规划不启动任务或授权真实操作（R8） | 父 [prd](../prd.md)、[evidence](evidence.md)；C5 [implement](../../11-15-browser-delivery-regression/implement.md)；频道编号约定 | 规划收敛为自审，最终人工审查为门禁；2026-12-29 仅批准 C5 集成验证、隔离凭据/服务与抛弃操作；历史状态/权限不改写；父任务不自动验收。 | 清单/证据字段（B1–B16、H2.1–H2.7） | 保留历史授权，当前仅批准 C5；父任务未验收。 |
| P-AC10 | Quick 捕获一致/仅变更/无文件；7 天/默认与可选容量规则排除手动/保护记录，失败保留旧数据并诚实报告存储（R10、R12、R13） | C6 [prd](../../11-15-periodic-design-snapshots/prd.md)、[c6-evidence-matrix](../../11-15-periodic-design-snapshots/research/c6-evidence-matrix.md)、[s5-progress](../../11-15-periodic-design-snapshots/research/s5-progress.md)、[h2-completion](../../11-15-periodic-design-snapshots/research/h2-completion.md) | C6 S5 多项 Proven 但保留 Partial/限制：R1/AC1a 文件观察较弱、R10b/AC11b 无组合测试、M4 最终清除写锁、SEC-M1/L1/L2 待人工决策、export-H1、guest-only F2；H2 严格正预算/暂停/准入/独立保留清理已自动验证（2026-12-12）；H3/H4 未实施、H5 未闭合；浏览器延期。 | B10、B11；H2.2–H2.4、H2.6 | 真实采集、无变化跳过已测；H2.4、H2.6 仅合成，H2.3、H2.5 真实加合成；[快速非空容量预估](../../11-15-browser-delivery-regression/research/browser-results.md#b11-快速历史预估)通过，未执行删除；H3–H5 仍待补。 |
| P-AC11 | 管理 quick 恢复保护实际前态，并发/故障原子，保留文件/当前身份/私有历史并防止级联/ABA 丢失，已完成回放精确（R14） | C6 [c6-evidence-matrix](../../11-15-periodic-design-snapshots/research/c6-evidence-matrix.md)（R8/R9/R10/AC7/AC8/AC11）、[h2-completion](../../11-15-periodic-design-snapshots/research/h2-completion.md)；RWG [verification](../../archive/2026-12/11-29-restore-write-guard/verification.md)、[integration](../../archive/2026-12/11-29-restore-write-guard/integration.md) | C6 S3b 故障注入 42/42、真实 SQLite 并发、身份/文件/审计保留、已应用回放；Partial：A→B→A 与已退役提案组合未测、时间过期后回放未测；RWG rotate+advance 仅代码/API/组件/合成 WAL 验收；C6 S4d 为合成数据 live walk；任务 2026-12-12 行政关闭，浏览器延期。 | B12；H2.7 | 恢复、保护再恢复及旧页拒绝通过；未实测全部私有回放。 |
| P-AC12 | 每次定时/手动全量集含已验证 DB/文件与全部捕获活跃项目的新双原件，不包含密钥/程序/临时/自备份，不产生 live 修复副作用（R13、R15） | C7 [prd](../../archive/2026-12/11-15-system-full-backups/prd.md)；C7 六个孙任务；C7-F [verification](../../archive/2026-12/12-16-c7-followups/verification.md)；C8 F-main-gate（C7 663 passed） | C7 六切片完成（2026-12-15），原始技术失败保留；C7-F 全量后端 4938 passed、前端 1284 node+1750 组件、窄浏览器 13 PASS（0 活跃项目、合成接收端，原生 picker NOT RUN）；接受限制：stale 对比、覆盖下降、Bandit 发现、新 T/终审 NOT RUN；C5 B13 延后。 | B13 | 手动/定时各 2 个活动项目双原件已核对；[B13 补验](../../11-15-browser-delivery-regression/research/browser-results.md#b13-整包下载)授权 ZIP 下载与 9 个成员完整性通过；原生保存此前阻塞，本次按用户要求跳过（SKIPPED，非 PASS）。 |
| P-AC13 | 非管理员 archive/backup/read/download/compare/policy/restore 全部拒绝且无泄露/写入；管理员仅经新专用边界管理他人项目（R16） | C2/C3/C6/C7/C8 API 测试；C6 c6-evidence-matrix（R7/AC5/AC6）；C7 prd（AC4）；C8 [E-main-gate](../../archive/2026-12/11-15-system-backup-recovery/research/E-main-gate.md) | 各子任务均有自动 API/组件拒绝证据；C6 非管理员/Agent 未 live walk（交 C5 B15）；C7 窄浏览器 13 检查；C8 精确七路由、匿名 401 no-store 与恢复 API 拒绝；本轮普通用户/Agent/角色丢失/管理员他人项目 实测见 B15。 | B15；H2.1、H2.5 | 两组 10 项拒绝与降权重读通过；未穷举在途降权。 |
| P-AC14 | 服务器本地每日定时、无重复/重叠、失败/重启/DST 与独立 age/space 组清理按策略；手动/最新可用/活跃源受保护（R10、R17） | C7 [prd](../../archive/2026-12/11-15-system-full-backups/prd.md)（R4/R7）；C7D [prd](../../archive/2026-12/12-13-c7-jobs-api/prd.md)；C7-F verification；C8 F-main-gate | C7D OS 本地时钟/DST/时区/回拨/重启/追赶/重试/重叠测试；C7-F 窄浏览器与主机时钟回拨观察；C8 round5/6 保留旧保护自动替换与启动清理；真实临近定时运行 B14 与 7/30/size-off 默认见本轮记录；原始验收未测非空清理预览；时钟/空间边界由单元测试另列。 | B11、B14 | [原始预览](../../11-15-browser-delivery-regression/research/browser-results.md#b11-完整备份预览)少算 581,949 字节（FAIL）；`b6f08f8` 后[两入口容量复测](../../11-15-browser-delivery-regression/research/browser-results.md#b11-修复后复测)通过，非空策略仍选 1 组、保护 2 组。实际到龄与执行清理未测。 |
| P-AC15 | 已验证全量集恢复切换匹配 DB/文件，崩溃回滚、外部审计/控制与当前/归档会话安全失效；错误/部分/损坏/不支持/空间不足/重放不损坏运行系统（R18） | C8 [prd](../../archive/2026-12/11-15-system-backup-recovery/prd.md)、[execution-state](../../archive/2026-12/11-15-system-backup-recovery/research/execution-state.md)、[E-main-gate](../../archive/2026-12/11-15-system-backup-recovery/research/E-main-gate.md)、[F-main-gate](../../archive/2026-12/11-15-system-backup-recovery/research/F-main-gate.md)、[B-final-crash-evidence](../../archive/2026-12/11-15-system-backup-recovery/research/B-final-crash-evidence.md) | C8 自动范围 gate round 6（`final6`）接受：7881 passed、覆盖 94.13%/94.19%；round5 最旧保护自动删除；round6 四项修复（特殊路径、缺 package.json、启动中止日志、遗留 pin）；2026-12-28 真实浏览器 B16 抛弃实例 PASS 11/11 组（含两次杀进程、1280/390px 键盘、`/crf/` 代理；9 次测试恢复+主会话 1 次）；未验证真实 systemd 重启、Windows/UNC、桌面构建、真实断电、大数据、独立磁盘、删除错误、`recovery_blocked`、其他浏览器；早期 crash 阻塞为修复前历史。 | B16（历史 2026-12-28 运行不计作本轮重跑） | [B16 补验](../../11-15-browser-delivery-regression/research/browser-results.md#b16-维护期新写)：一次项目资料 PUT 命中维护 503，草稿保留且未落库；回档、旧凭据失效、保护回执和重新登录后保存通过。不推断其他写接口、在途请求或完整重测。 |
| P-AC16 | 已接受写者分类与 26 条身份敏感管理门拒绝旧/在途覆盖与旧 ID 命令，设计/当前文件不损坏；输入保留，核心 TARGET_CHANGED 不可覆盖/回放，附加豁免有据，相关路径全过前恢复保持阻塞（R19） | RWG [prd](../../archive/2026-12/11-29-restore-write-guard/prd.md)、[verification](../../archive/2026-12/11-29-restore-write-guard/verification.md)、[integration](../../archive/2026-12/11-29-restore-write-guard/integration.md)、[import-verification](../../archive/2026-12/11-29-restore-write-guard/import-verification.md)；C6 c6-evidence-matrix（R11a/R11b/AC12a–d）；C4 implement | RWG 代码验收通过（67=19+26+22；后端 2944/91.1163%、前端 v5）；import race 2 RED 修复；浏览器/Sortable/桌面/真实恢复未验证；C6 已整合 rotate+advance 并 walk 恢复→旧页面部分路径，AC12d 旧 ID/排队/其他写者/豁免仅自动测试；old-client 428 与成对发布为已接受边界，非实施/部署授权；同 incarnation 漂移仍允许。 | B12、B15；H2.7 | 恢复后旧页 409，重载后可保存；非 26 路逐一浏览器测试。 |

## 3. C5 场景编号交叉引用

场景定义以 [acceptance-checklist.md](../../11-15-browser-delivery-regression/acceptance-checklist.md) 为准；H2.1–H2.7 的七项来自 C6 [h2-completion.md](../../11-15-periodic-design-snapshots/research/h2-completion.md)「统一浏览器验收交接」，由清单细化。

| 场景 | 对应 P-AC | 说明（历史交接） |
| --- | --- | --- |
| B1 | P-AC5 | 域编辑/清空/取消/重开与设计器/访视 aCRF。 |
| B2 | P-AC2、P-AC3 | 管理员独立留档与双原件。 |
| B3 | P-AC2、P-AC3 | 旧校验值不变与新差异捕获。 |
| B4 | P-AC4 | 同项目 quick/formal/group 对比/过滤/Word 摘要。 |
| B5 | P-AC6 | 独立编辑者过期拒绝、输入保留与取消。 |
| B6 | P-AC6 | 审阅覆盖、第三写再冲突、撤回与重做。 |
| B7 | P-AC7 | 手动正式删除取消/确认；可抛弃范围回收/清除不毁坏系统集。 |
| B8 | P-AC6、P-AC8 | 字段复制草稿/保存/取消/撤销与 Word 导入→设计器→导出回归。原严格比对 FAIL（4/5 行、8/10 格）；`30cf743` 后 [Chrome 共享预览组件复测](../../11-15-browser-delivery-regression/research/browser-results.md#b8-修复后复测)两种模式均 PASS（5/5 行、10/10 格）。 |
| B9 | P-AC8 | 390px 与 `/crf/` 历史/策略/冲突/恢复冒烟。 |
| B10 | P-AC10 | 未发送草稿、真实五分钟 quick 捕获、未变更不重复、无文件。 |
| B11 | P-AC4、P-AC10、P-AC14 | 清理预览 7/30 默认、size off、手动/保护/最新可用排除；含 C6/C7 历史交接。 |
| B12 | P-AC11、P-AC16 | quick 恢复预览/取消/第三写/审阅/确认/保护前态；旧编辑者过期写入拒绝。 |
| B13 | P-AC12 | 管理手动全量运行多活跃项目+回收数据，新 2N 原件/自动布局。 |
| B14 | P-AC14 | 可抛弃环境临近服务器本地定时运行/状态/自动来源。 |
| B15 | P-AC13、P-AC16 | 普通用户/Agent/角色丢失迟到请求拒绝；管理员他人项目流程。 |
| B16 | P-AC15 | 已验证全量集预检/取消/确认/维护/重连/新登录；历史 2026-12-28 通过不代替本轮。 |
| H2.1 | P-AC13 | 管理员真实登录，普通用户/Agent 拒绝安全预算读取与保存。 |
| H2.2 | P-AC10 | 未配置暂停、严格正预算输入、保存/取消与重读持久化。 |
| H2.3 | P-AC10 | 低于用量显式确认、409 后重读、确认复位与草稿保留。 |
| H2.4 | P-AC10 | 预算与额度代码矛盾、5xx/传输不确定保持未确认，仅受控读取不自动 PUT。 |
| H2.5 | P-AC13 | 角色丢失、页面切换、退出及迟到响应不发布。 |
| H2.6 | P-AC10 | 真实状态单元格六种预算/保留清理复合原因，不伪装暂停为成功。 |
| H2.7 | P-AC11、P-AC16 | 恢复与旧页面写入保护的跨页面/跨标签验收。 |

## 4. 本轮证据与未闭合限制

- **本轮运行证据：** 由主会话记录于 [browser-results.md](../../11-15-browser-delivery-regression/research/browser-results.md)；清单见 [acceptance-checklist.md](../../11-15-browser-delivery-regression/acceptance-checklist.md)。
- **不计作本轮通过：** 历史关闭/行政接受、自动测试、窄浏览器 13 PASS、C8 2026-12-28 B16 抛弃实例通过，均只作为历史证据；本轮结果由 lead 以 PASS/FAIL/BLOCKED/NOT RUN/NOT APPLICABLE 单独记录。
- **2026-12-29 遗留项复核**（任务 [12-29-c6-safety-h3-h5](../../archive/2026-12/12-29-c6-safety-h3-h5/implement.md)，代码为 `f970f22`，已合并 `main`，未部署）。第 1、2 节保留当时的状态，后续状态以本表为准：

| 遗留项 | 现状 | 依据或原因 |
| --- | --- | --- |
| C6 H3、M4 | 已实现 | 快速历史超过 256 MiB 或 5,000 条时，手动与自动彻底删除都拒绝，先分批清理。合成数据写锁最长 0.71 秒，不代表生产规模 |
| C6 H4、SEC-L2 | 已实现（单进程） | 恢复预览和执行最多等 10 秒，并先于下一个后台项目 |
| C6 H5、R10b/AC11b、R1/AC1a、快速历史到龄删除 | 已补自动测试 | [C6 证据矩阵补充](../../11-15-periodic-design-snapshots/research/c6-evidence-matrix.md#follow-up-2026-12-29-task-12-29-c6-safety-h3-h5) |
| export-H1 | 部分关闭 | `ANALYZE` 后可以导出；UNC 只验证路径写法，未在 Windows 主机实测；生成列回退仍拒绝导出 |
| SEC-M1 | 由 H2 全局预算约束 | 预算默认未设置，此时暂停采集；没有按用户的配额 |
| SEC-L1 | 保留 | 删除只释放数据库内部空间，不归还磁盘；不做在线 `VACUUM` |
| guest-only F2 | 保留 | 本机无法取得宿主机冷读或接近生产的证据 |
| C4 前端覆盖率 | 已关闭 | 四项均高于 80%，数值见任务记录 |
| C4 默认并行测试超时 | 空闲主机通过 | 主机同时跑后端全量时仍出现过 5 秒超时；未放宽时限 |
| C7-F 覆盖率下降 | 见任务记录 | 后端覆盖率与基线的对比在任务记录；当时的 FAIL 作历史保留 |
| Bandit 与终审 | 见任务记录 | 发现数、与基线的差异和审查结论在任务记录 |
| C8 未验证项 | 保留 | 真实 systemd 重启（本会话无法使用用户级 systemd）、Windows/UNC 主机、真实断电、独立磁盘、大数据；`recovery_blocked` 与删除错误只有自动测试 |
| B13 | 保留 | 用户选择跳过 |

- 各任务原始未测的平台、视觉、规模和生产项，均不因本矩阵关闭。
