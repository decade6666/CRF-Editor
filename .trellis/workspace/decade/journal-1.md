# Journal - decade (Part 1)

> AI development session journal
> Started: 2026-09-29

---



## Session 1: Archive designer-copy-field-draft after PR #85 merge
<!-- trellis-session: v=2 fp=3740dff672e83bb9 -->

**Date**: 2026-09-29
**Task**: Archive designer-copy-field-draft after PR #85 merge
**Branch**: `main`

### Summary

Archived 08-28-designer-copy-field-draft: designer regular-field copy now defers to a local __draft__ row persisted at save; PR #85 merged into main (5d7102e). Repaired task metadata (branch fix/designer-copy-field-draft, base main) and set repo-local git identity; 66 dirty Trellis platform files left untouched as unrelated parallel work.

### Git Commits

| Hash | Message |
|------|---------|
| `5d7102e` | fix(frontend): defer regular field copies until save |

### Status

[OK] **Completed**


## Session 2: Designer label OIDs system-managed + draft seed follow-up (PR #86, #87)
<!-- trellis-session: v=2 fp=02c99fddbd8d1520 -->

**Date**: 2026-09-29
**Task**: Designer label OIDs system-managed + draft seed follow-up (PR #86, #87)
**Branch**: `fix/designer-label-oid-followup`

### Summary

Form designer label OIDs are now system-managed (controlled type selector, label OID session, save-path placeholders, fork vs in-place routing) with backend startup normalization of non-placeholder label OIDs (PR #86). Post-merge review follow-up (PR #87): drafts carry a creation-time __labelOidSeed so re-selecting a draft after picking a library candidate no longer reuses the candidate OID; added guard tests for autocomplete session writes, multi-project migration, and init_db wiring. CI green; task archived via branch chore/archive-09-29-designer-label-oid. Found: auto-merge merges before CI finishes because the free private repo has no required checks.

### Git Commits

| Hash | Message |
|------|---------|
| `1bce061` | fix(designer): keep label OIDs system-managed |
| `f61f68b` | fix(designer): seed draft label OIDs from creation snapshot |

### Status

[OK] **Completed**


## Session 3: Wrap up 09-29 tasks: gated merges verified, tasks archived
<!-- trellis-session: v=2 fp=ef2c842c89ddeb92 -->

**Date**: 2026-09-30
**Task**: Wrap up 09-29 tasks: gated merges verified, tasks archived
**Branch**: `chore/archive-09-29-designer-tasks`

### Summary

PR #89 (CI merge gate) and PR #90 (designer autocomplete fixes) both merged by the new ci.yml merge-owner-pr job after the four CI jobs and gitleaks passed; both Trellis tasks archived to .trellis/tasks/archive/2026-09/ via PR #91.

### Git Commits

| Hash | Message |
|------|---------|
| `6e6d48f` | ci(workflows): merge owner PRs only after CI passes |
| `8541631` | fix(designer): keep autocomplete input on rejected candidate picks |
| `a262391` | chore(task): archive 09-29-auto-merge-after-checks |
| `7bab650` | chore(task): archive 09-29-designer-autocomplete-candidates |

### Testing

- [OK] Live gate evidence: PR #89 run 36564034189 (4 jobs success 11:48:44-11:50:12Z, merge job 11:50:21-11:50:28Z after 'gitleaks on 6e6d48f: success', merged 11:50:26Z by app/github-actions -> 99f536c); PR #90 run 36564626819 ('gitleaks on e4ed92b: success', merged 11:55:53Z by app/github-actions -> 68619f2). No manual merges; deleted workflows never ran.

### Status

[OK] **Completed**

### Next Steps

- After PR #91 merges: remove both worktrees, delete local+remote branches fix/designer-autocomplete-candidates and ci/auto-merge-after-checks; user-side: delete unused GITEE_* repository secrets.


## Session 4: Word 填写线最长 20 个字符（预览 + 导出）
<!-- trellis-session: v=2 fp=da9107840b2429ba -->

**Date**: 2026-09-30
**Task**: Word 填写线最长 20 个字符（预览 + 导出）
**Branch**: `main`

### Summary

Trellis 任务 09-30-word-underline-limit 全流程：需求讨论定稿（自动生成文本填写线最多 20 个 _，≈3.8cm；手输下划线、|__| 输入格、legacy 16 根不变）；双栈 FILL_LINE_MAX_CHARS 80→20 + renderCtrlHtml/renderCtrlTextHtml 首段生成线 max-width:10.0em 截停 .word-page flex 拉满；设计器/访视 inline 默认值回退改走 renderCtrlTextHtml。后端定向 79 passed、前端 721 passed、lint 0 errors、build OK；浏览器实测与导出 docx 核验通过；PR #97 已自动合并（含 main 前移合并 7885e3a，合并树复验 763 前端全过）。

### Git Commits

| Hash | Message |
|------|---------|
| `3bd21c8` | feat(fill-line): cap auto-generated text fill-line at 20 underscores in export and preview |
| `ec51c11` | docs(fill-line): sync 20-underscore cap contract in spec and module docs |

### Status

[OK] **Completed**

## Session 5: 日期时间/时间字段支持仅到小时格式

**Date**: 2026-09-30
**Task**: 日期时间/时间字段支持仅到小时格式（09-30-date-time-hour-format）
**Branch**: `feat/date-time-hour-format`

### Summary

Trellis 任务 09-30-date-time-hour-format 全流程（Opus 规划 + trellis-implement/trellis-check 子代理执行 + 主会话浏览器实测）。新增共享 `dateFormatOptions.js`（日期时间 +`yyyy-MM-dd HH`；时间 +`HH`/`hh AP`），预览 `renderPart` hasBox 修复丢「时」缺陷，后端 `render_date_time_placeholder`/`resolve_time_precision` 统一导出文本与控件权重（秒级格式列宽按实际文本对齐，D3），启动规范化映射补小时键且契约测试改解析真实 JS 列表，Word 导入严格识别仅到时占位（`…日  |__|__|时`→`yyyy-MM-dd HH`、整格 `|__|__|时`→`HH`），共享 fixtures 新增 5 用例。前端 725 passed / lint 0 errors / build OK，后端 978 passed / 2 skipped / 4 xfailed；浏览器实测下拉/预览/导出/再导入闭环通过。PR #95 的 pull_request CI 两次未触发（main 两度前移导致 merge ref 失效，mergeStateStatus DIRTY），关闭后重建 PR #99 并两轮合并 main 解决冲突（模板查询 §12 保留、本任务改 §13；fixtures 与生成器输出核验零漂移），合并树复验前端 770 / 后端 995 全过，CI 绿后自动合并（bd75310）。工作树与分支已清理，任务已归档（归档 chore 提交待用户指示）。

### Git Commits

| Hash | Message |
|------|---------|
| `7a5a804` | feat(field): support hour-only date-time and time formats |
| `061bce1` | merge: resolve changelog/spec conflicts with template-field-search and imported-log-row-label |
| `641bc8e` | merge: resolve changelog conflict with word-underline-limit |

### Status

[OK] **Completed**


## Session 6: Word 导入临时文件 IDOR 修复与过期清扫
<!-- trellis-session: v=2 fp=2001e6958872e028 -->

**Date**: 2026-10-08
**Task**: Word 导入临时文件 IDOR 修复与过期清扫
**Branch**: `main`

### Summary

落地 10-08-docx-temp-ownership 全部 AC：临时编号改 32 位十六进制并在存储文件名内嵌上传者+项目归属，5 个编号接口统一归属校验、外来编号与缺失编号逐字同响应；24h TTL 过期清扫（每小时后台循环，复用 CRF_DISABLE_BACKGROUND_JOBS 门禁）；扩展名大小写归一并修复大写上传无法执行的历史缺陷；清扫/导入竞态统一返回过期 400。新增 test_docx_temp_isolation 42 例，全量 1026 passed/4 xfailed。四路审查（安全×2、trellis-check、code-review+6 视角）全部通过，阻塞项清零。浏览器 E2E：A 全流程含 LibreOffice 截图面板、B 五接口逐字同缺失、文件名格式与导入后清理验证。文档：契约 §4 条款 6-8、README 中英、CLAUDE.md ×2、index.json、决策日志 session.log。前端零改动。

### Git Commits

| Hash | Message |
|------|---------|
| `c28f03b` | fix(docx): Word 导入临时文件改用 32 位编号并校验上传者归属 |
| `29d3669` | feat(docx): 过期的 Word 导入上传每小时自动清理 |
| `db32cf7` | docs(docx): Word 导入临时文件归属与过期清理文档同步 |
| `1d8062d` | docs(spec): 契约 §4 补临时编号归属与过期清扫条款 |
| `8405b1f` | fix(docx): 清扫与导入并发时统一返回过期提示并同步措辞 |

### Status

[OK] **Completed**


## Session 7: 本机 pre-commit 门禁（10-08-pre-commit-gate）
<!-- trellis-session: v=2 fp=e9fec7f18088b485 -->

**Date**: 2026-10-08
**Task**: 本机 pre-commit 门禁（10-08-pre-commit-gate）
**Branch**: `main`

### Summary

CI 删除后补上本机提交前门禁：版本化 .githooks/pre-commit（gitleaks v8.30.1 git --staged --verbose 暂存区扫描、git diff --cached --check、暂存 .py 的 py_compile、条件 ruff format --check），从 8ed19cd^ 逐字节恢复 .gitleaks.toml allowlist；core.hooksPath 已启用（所有 worktree 共享）。评审发现并修复非 ASCII 文件名 fail-open（core.quotePath=false）。AC1-AC9 全过；合并 main 后后端 1028 passed/4 xfailed、前端 790/0。归档提交时钩子在主检出拦下 prd.md 尾随空白并已修复。

### Git Commits

| Hash | Message |
|------|---------|
| `75a7dbe` | chore(hooks): 新增本机 pre-commit 门禁（gitleaks 暂存区扫描与快速自检） |
| `6ac0ab7` | docs: 同步 pre-commit 门禁说明至 README 与项目文档 |
| `11336bf` | docs(spec): Git 与工具规范补充本机 pre-commit 门禁条款 |
| `907e42b` | chore(merge): 同步主分支并合并 Change Log 双条目 |
| `301b870` | chore(merge): 合入本机 pre-commit 门禁任务分支 |

### Status

[OK] **Completed**


## Session 8: 10-08-test-isolation：后端测试会话隔离真实资源并引入覆盖率统计
<!-- trellis-session: v=2 fp=4994e963c95788ee -->

**Date**: 2026-10-08
**Task**: 10-08-test-isolation：后端测试会话隔离真实资源并引入覆盖率统计
**Branch**: `main`

### Summary

conftest 导入前强制 DB/上传路径到会话临时根（空密钥兜底、清 CRF_ENV、atexit+夹具双清理），会话级重定向截图/Word 导入临时目录；导出权限测试自建临时库；新增守卫测试；pytest-cov~=4.1 仅统计（基线 84%）。零配置 worktree 与主检出均 1030 passed/4 xfailed，主检出真实配置/上传/数据库前后快照一致；生产代码零改动。插曲：Bash cwd 每次重置导致早期两次误在主检出跑套件（已评估无损并写入记忆）；归档提交被 pre-commit 门禁拦下（规划文档尾随空格）后修正重提。

### Git Commits

| Hash | Message |
|------|---------|
| `68868e2` | test(backend): 测试会话隔离真实数据库与上传目录，并引入覆盖率统计 |
| `ff68f81` | docs(spec): 后端质量规范补充测试会话隔离契约 |
| `a7c37e9` | chore(merge): 同步主分支并合并变更日志条目 |
| `90a1962` | chore(merge): 合入测试会话隔离任务分支 |

### Status

[OK] **Completed**


## Session 9: 模板字段查询：来源直显表单 OID 与名称 + 表单 OID 检索
<!-- trellis-session: v=2 fp=2f2531c83b0df4ab -->

**Date**: 2026-10-09
**Task**: 模板字段查询：来源直显表单 OID 与名称 + 表单 OID 检索
**Branch**: `worktree-template-field-source-form-oid`

### Summary

来源列内联显示表单 OID 与名称；检索新增表单 OID 候选，按字段强、表单强、字段模糊、表单模糊四组排序；后端 sources[].form_code 增量字段并兼容旧库缺列；本地合入 main 并归档（271b622），未推送远端。

### Main Changes

- 后端：TemplateFieldSource 新增 form_code（空白、NULL、缺列均为 null），只读探测 form.code，合并与排除语义不变
- 前端：rankTemplateFieldMatches 复用共享模糊排序分域组合并按首现去重；来源列改为只读多行直显，不再弹出、不可复制
- 测试：后端 16→18 例、前端 28→48 例；文档同步 README 中英、三处 CLAUDE.md、cross-stack-contracts §12

### Git Commits

| Hash | Message |
|------|---------|
| `f8eccf4` | feat(template): 模板字段查询直显来源并支持表单OID检索 |
| `cb5fcaa` | docs(spec): 同步模板字段查询契约与任务记录 |
| `078aaa1` | chore(merge): 同步主分支并保留两项功能文档 |
| `1bef604` | docs(task): 记录模板字段查询整合验收结果 |

### Testing

- [OK] 前端：定向 74 / 全量 790 通过，lint、build 通过；templateFieldSearch.js 行 100% / 分支 91.53% / 函数 100%
- [OK] 后端：在最终 main 6580fc9 上重跑，定向 18 / 全量 1030 通过 + 4 xfailed
- [OK] 浏览器实测：DM 检索顺序、来源直显、复制、分页、重开保留、明暗主题与窄屏通过；整合后构建复查通过

### Status

[OK] **Completed**

### Next Steps

- 是否推送远端由用户决定；主副本 frontend/dist 需执行 npm run build 后才显示新界面

## Session 10: 10-08-small-defects：集中修复六个已核实小缺陷

**Date**: 2026-10-09
**Task**: 集中修复六个已核实小缺陷（复制丢样式 / 导出吞错 / 会话令牌竞态 / 删项目先删 Logo / 500 无堆栈 / 估算重复扣减）
**Branch**: `fix/small-defects`（已合入 main 并删除）

### Main Changes

- 后端：新增 `form_field_copy.py`（三条复制路径共用按模型列推导的复制函数）；`export_project_to_word` 透传 `ExportError`（400 + detail/code）且路由清理临时文件；`security_headers_middleware` 记录未处理异常堆栈；`build_cleanup_plan` 剩余容量只扣一次；`purge_project` 返回 Logo 相对文件名，两条彻底删除路径提交后经 `logo_storage_service.delete_file` 删文件（统一策略，兜底非法文件名）
- 前端：`useApi.js` 会话令牌守卫（`_buildRequestAuth`/`_isCurrentSession`），迟到响应不得覆盖或清除新会话令牌；契约 §3 第 4、5 条改写
- 测试：后端 67→69 文件（1030→1038 通过），前端 790→824 通过（新增 useApiSessionRace 34 例）；`helpers.commit_probe` 收拢 after_commit 观察块
- 审查整改：trellis-check（1 Low）+ code-review 十角度 24 项单票验证（6 CONFIRMED 全修、17 REFUTED 不扩展）；一段会话注入的越权"二轮改动"（export 裸 unlink 分支）已回退并复实

### Git Commits

| Hash | Message |
|------|---------|
| `d094d58` | fix(recycle-bin): 清理计划的估算剩余容量不再重复扣减 |
| `872946c` | fix(main): 未处理异常返回 500 时记录完整堆栈 |
| `3b67699` | fix(forms): 表单复制保留字段全部展示属性，三条复制路径共用复制函数 |
| `ff8768d` | fix(export): Word 导出的具体错误原样返回，不再被吞成通用失败 |
| `2708bab` | fix(admin): 彻底删除项目时先提交数据库再删除 Logo 文件 |
| `fbb1f37` | fix(auth): 迟到的响应不再覆盖或清除新会话的令牌 |
| `c7c1743` | fix(admin): 项目 Logo 清理统一走 logo 存储服务并兜底非法文件名 |
| `f5d32e5` | fix(export): 导出临时文件删除失败记录告警 |
| `204f1a1` | test(backend): 表单复制测试复用共享夹具并补齐类型注解 |
| `5f86be4` | docs(small-defects): 模块文档、README 计数与变更日志同步 |
| `0b3f1bc` | docs(spec): 会话作用域令牌契约与六项修复的代码规范同步 |
| `e837f6b` | chore(merge): 合入小缺陷修复任务分支 |

### Testing

- [OK] 后端：分支上 1038 通过 + 4 xfailed；合入后在最终 main（e837f6b）重跑同结果；TOTAL 覆盖率 84% 持平，改动文件无一下降（export 路由 72%→78%，purge 服务与新模块 100%）
- [OK] 前端：824 通过 / 0 失败，lint 0 错误（警告数与基线一致），build 通过
- [OK] 浏览器实测：复制表单后四个展示属性逐字节保留（计算样式 + 截图）；aCRF 导出错误界面直显具体 detail、API 返回 400 EXPORT_DATA_INCOMPATIBLE，非 aCRF 200 对照正常
- [OK] 审查：Haiku 前端只读审查、Sonnet 安全审查（无 High/Critical，令牌字符串即会话身份已核实）、trellis-check 补修后复查无 High/Low

### Status

[OK] **Completed**

### Next Steps

- 既有问题记录为后续任务素材：跨标签页响应体/缓存同步、`_pending` 去重误删、模板兼容列清单、前端测试桩共享模块、`config.py` 同类吞错
- 生产部署需另行执行（本次仅本地 main + 已推送）

## Session 10: 前端组件挂载测试：vitest + @vue/test-utils + happy-dom
<!-- trellis-session: v=2 fp=fmt-j10 -->

**Date**: 2026-10-09
**Task**: 10-08-frontend-mount-tests
**Branch**: `test/frontend-mount-tests`

### Summary

devDependencies 精确固定 vitest@5.0.3 / @vue/test-utils@2.5.1 / happy-dom@20.14.5；独立 vitest.config.js（include 只收 tests/component/**/*.spec.js）；setup.js 全局注册 Element Plus + ElMessage spy + 自动卸载；三个种子 spec（DesignNotesDialog 4 例 / SessionTimer 4 例 / 环境冒烟 1 例）。实现与文档由并行执行会话产出，本会话独立复推 RED/变异证据、合入 main 解决 6 处文档冲突、跑全部终审门禁并应用 3 条 code-review 修复（计数 68→69、模块基线注记、TOKEN_STORAGE_KEY 改导入）。合入 main（d89cb8d），未推送。

### Git Commits

| Hash | Message |
|------|---------|
| `3a1a911` | test(frontend): 引入 vitest 与 @vue/test-utils 组件挂载测试 |
| `c356aae` | docs(spec): 前端质量规范补充组件挂载测试约定 |
| `b2e11f7` | chore(merge): 同步 main 并合并文档冲突 |
| `e1750fb` | fix(frontend): 终审修正测试计数与令牌常量导入 |

### Testing

- [OK] node --test 824/0；vitest 3 文件 9 用例无 [Vue warn]；lint 0 errors；build 通过；prettier clean；npm audit 13 条零新增
- [OK] 三门禁：trellis-check（AC1–AC7 + hook 时序实证）、Haiku 只读（3 Low 0 阻塞）、code-review（3 条已修）

### Status

[OK] **Completed**

## Session 11: 测试会话隔离真实配置来源
<!-- trellis-session: v=2 fp=fmt-j11 -->

**Date**: 2026-10-09
**Task**: 10-08-test-config-isolation
**Branch**: `test/test-config-isolation`

### Summary

conftest 在 import main 前重定向 CONFIG_FILE 到会话临时根（不存在文件）、清除强制三项外的全部 _ENV_OVERRIDE_MAP 变量、密钥改为无条件会话随机；新增路径/环境变量两条守卫（失败只列名）；删除按名导入 CONFIG_FILE 陷阱；_TEST_CONFIG 补 database 指向会话临时根（code-review 发现注入配置原指向仓库根真实库）+ get_config.cache_clear() 导入顺序自愈 + DB_PATH 单一来源。多角度复审 8 路全收敛，处置矩阵入 verification.md。合入 main（de78f0c），未推送。

### Git Commits

| Hash | Message |
|------|---------|
| `3fbea07` | test(backend): 测试会话不再读取真实 config.yaml 与外部 CRF_* 配置变量 |
| `774c95b` | docs(spec): 测试会话隔离契约补充配置来源 |
| `bd3bccd` | test(backend): 测试注入配置的数据库路径指向会话临时根 |
| `a8d0010` | docs: 记录配置隔离复审处置与测试配置加固 |
| `a9f3b63` | refactor(tests): 会话数据库路径收敛为单一常量 |
| `08c8355` | test(backend): 配置缓存自愈清空与强制键绊线注释 |
| `6ace09b` | chore(merge): 同步 main 并合并测试策略与变更日志 |

### Testing

- [OK] 全量 1042 passed / 4 xfailed（毒文件在场/哨兵变量/敌意 8 变量/真实 config.yaml 拷贝四种条件均验证），TOTAL 84%
- [OK] 合入后主目录：后端 1042/4 + AC5 config.yaml sha256 前后一致；前端 824/0 + 9 vitest + lint/build 通过
- [OK] trellis-check 0 缺陷；后续改进记录：CRF_DISABLE_BACKGROUND_JOBS setdefault、_CONFIG_DIR 生产接缝 set_config_file()

### Status

[OK] **Completed**


## Session 12: backend-format 本地合入与归档
<!-- trellis-session: v=2 fp=fb92b08368f6eb1c -->

**Date**: 2026-10-09
**Task**: backend-format 本地合入与归档
**Branch**: `main`

### Summary

后端 Ruff format-only 配置与 134 个 Python 文件的纯格式整理已本地合入；完成行尾规范、AST 等价、全量测试、钩子验证及独立 Trellis 归档。

### Main Changes

- 本地合入代码提交 2f702eb；独立归档提交 0bb61d6。

### Git Commits

| Hash | Message |
|------|---------|
| `2f702eb` | chore(merge): 合入后端格式化分支 |
| `0bb61d6` | chore(task): 归档后端格式化任务 |

### Testing

- [OK] 后端 1027 passed / 4 xfailed；Ruff format --check、归一化 AST 比较、pre-commit 三场景复测通过。

### Status

[OK] **Completed**

### Next Steps

- 推进既有 export-layer-cleanup 子任务；不推送。


## Session 13: legacy-cleanup 本地合入、浏览器补验与归档
<!-- trellis-session: v=2 fp=4ed94b609f10f197 -->

**Date**: 2026-10-09
**Task**: legacy-cleanup 本地合入、浏览器补验与归档
**Branch**: `main`

### Summary

退役性能埋点与死代码清理已本地合入；补录隔离浏览器冒烟结果并完成独立任务归档。

### Main Changes

- 代码合入 f56a92d；归档提交 24cc83e；无推送或部署。

### Git Commits

| Hash | Message |
|------|---------|
| `f56a92d` | chore(merge): 合入退役代码清理分支 |
| `24cc83e` | chore(task): 归档退役代码清理任务 |

### Testing

- [OK] 后端 1027 passed / 4 xfailed、覆盖率 84%；前端 818 node:test + 11 vitest 通过，lint/build 通过。补充浏览器窄范围冒烟：登录、表单/设计器切换、新建字段保存、快速编辑打开通过；33 个请求均 200/201。

### Status

[OK] **Completed**

### Next Steps

- 继续 export-layer-cleanup；backend-dedup 等待 codelists.py 文件租约释放。


## Session 14: 引用删除审查跟进合入本地 main 并归档
<!-- trellis-session: v=2 fp=4c70497426a41de1 -->

**Date**: 2026-10-10
**Task**: 引用删除审查跟进合入本地 main 并归档
**Branch**: `main`

### Summary

完成引用删除复审跟进：修复四类批量删除接口的跨租户引用状态探测，补足后端 27 条与前端 29 条经变异验证的回归测试，校正文档与规格；后端 1098 passed / 4 xfailed、覆盖率 85%、ruff 通过，前端 node:test 893、vitest 11、lint 0 errors、build 通过。以 4 个分组提交和合并提交 5bcb961 合入本地 main（未推送、未部署），合入后冒烟测试后端 73、前端 82；归档 Trellis 任务为 ecc4ca9。浏览器未重跑，生产部署由用户执行。

### Git Commits

| Hash | Message |
|------|---------|
| `6e6a8cb` | fix(security): 批量删除引用预检限定本项目 id |
| `ab703ad` | test(reference-delete): 补强引用删除回归测试 |
| `f3fc979` | docs(reference-delete): 同步审查跟进文档与索引 |
| `bb419f2` | docs(spec): 更正引用删除与权限规格 |
| `5bcb961` | chore(merge): 合入引用删除审查跟进与批删隔离修复 |

### Status

[OK] **Completed**


## Session 15: 导出层整理合入本地 main 并归档
<!-- trellis-session: v=2 fp=7d14cb83cf23f376 -->

**Date**: 2026-10-10
**Task**: 导出层整理合入本地 main 并归档
**Branch**: `main`

### Summary

删除不可达 unified_landscape 导出分支并合并重复渲染（选项标签单一实现、结构行/控件分派共用、_add_forms_content 按版式拆分 cx 32→7），数据库导出移入独立模块；全程以任务本地金标（82 ZIP 条目逐步 0 差异）证明导出字节不变。合入前修正评审发现的过时测试描述、xfail 规范与残留表述范围；两个 changelog 冲突保留双方条目。合入后 main：后端 1098 passed / 0 xfailed、覆盖率 85%、ruff 干净、parity plain+annotated 均 exact 1.0、前端 node:test 893 + vitest 11、width fixtures 49 通过。未推送、未部署；worktree 与分支删除待用户确认。共享 worktree 中两处无主类型注解经复核后保留（全量套件与格式检查通过）。

### Main Changes

- 代码提交 18e6699（--no-ff 合入 refactor/export-layer-cleanup，含 b445272/0cda92b/462d0b2/653452b/e06cc12/c36718d 六步重构与三个文档/测试提交）
- 新模块 backend/src/services/database_export_service.py；test_export_unified.py 描述校正并新增普通字段底纹断言（并行 checker 认领）
- spec 更正：quality-guidelines xfail 约定区分保留路径与彻底删除路径；cross-stack §5 填写线行重写为无宽度回退规则

### Git Commits

| Hash | Message |
|------|---------|
| `18e6699` | chore(merge): 合入导出层整理与文档更正 |
| `509ac90` | chore(merge): 同步主线引用删除修复 |
| `d0aa4ae` | refactor(export): 校正混合布局测试与类型标注 |
| `76d8b54` | docs(spec): 更正导出布局与 xfail 规范 |
| `09c784c` | docs(export): 同步导出模块文档 |

### Testing

- [OK] 后端全量 1098 passed / 0 xfailed（worktree 与 main 各跑一次）；覆盖率 TOTAL 85%（export_service 88%、database_export_service 94%）
- [OK] 金标对比 82 entries / 0 differences（合并后重新导出 vs Step 0 before）；parity CLI plain+annotated exact 1.0 / 0 mismatch；test_word_table_parity 4 passed
- [OK] 前端 npm test：node:test 893 passed + vitest 11 passed（worktree，node_modules 临时软链已删）；columnWidthPlanning 49 passed（main）
- [OK] ruff format --check 149 files clean；git diff --check clean；git grep unified_landscape -- backend 零命中；index.json 校验 28 services

### Status

[OK] **Completed**

### Next Steps

- 波次 D 仅剩 backend-dedup：基于当前 main 开新 worktree；若提取批删 helper 必须保持先按项目取 own_ids 再做引用预检（防跨租户探测），由 test_batch_delete_isolation.py 守护
- ELC worktree 与分支删除需用户单独确认


## Session 16: 导出层整理终检跟进与清理确认
<!-- trellis-session: v=2 fp=a0226a0666a55b77 -->

**Date**: 2026-10-10
**Task**: 导出层整理终检跟进与清理确认
**Branch**: `main`

### Summary

用户确认后完成 ELC 收尾：修正两处遗留 unified 测试注释与跨栈契约中无宽度回退表述（评审收尾发现），补记归档验证记录；删除 refactor/export-layer-cleanup 工作树并删除已合入分支（本地，未推送）。

### Main Changes

- 3ca5771: test_export_service.py / test_export_column_width_override.py 遗留 unified 注释改为历史键表述
- aeb5047: cross-stack §5 无宽度填写线回退限定为 helper 直调（生产导出均传显式宽度）

### Git Commits

| Hash | Message |
|------|---------|
| `d298c8f` | docs(task): 补记导出层整理终检记录 |
| `aeb5047` | docs(spec): 收窄无宽度填写线回退表述 |
| `3ca5771` | docs(test): 更正遗留 unified 注释 |

### Testing

- [OK] 后端 test_export_service.py + test_export_column_width_override.py 52 passed；ruff format --check 通过；git diff --check 干净

### Status

[OK] **Completed**

### Next Steps

- 波次 D 仅剩 backend-dedup（基于当前 main 开新 worktree）；其余 5 个旧 worktree 分支均已合入但归其他波次/会话，清理需逐个确认

## 2026-10-10 (session) — 波次 C 两项任务：前端规则收拢 + 临时资源生命周期

### Main Changes

- 前端共享规则收拢（`feat/shared-rule-convergence` → main `c38e31b`）：三组件预览纯函数收敛 `previewCellRender.js`；字典快捷增/改共享 `CodelistQuickEditDialog.vue`（含竞态守卫：opProjectId 捕获 + isOperationStale + confirmAdd/confirmSave 对齐 + FieldsTab load 身份门）；列宽存储键与导出收集收拢 `useColumnResize.js`；访视预览多行默认值修复；横向选项两空格 R8 对齐；aCRF 常量一致性测试。
- 临时资源生命周期（`refactor/temp-resource-lifecycle` → main `340f1be`）：`temp_paths.py` / `upload_streaming.py` / `await_drain.py` 三个叶子模块；.db 与 docx 上传流式限长直写（独占 0600、BaseException 清理、半成品零残留）；.db 临时文件入归属目录 + 24h 清扫（含 SQLite 边车）；六端点线程池化 + `await_with_drain` 取消排水。
- 修复合并暴露问题：`referenceDeleteWiring.test.js` 锚点随弹窗迁移（quickSaveCodelist → CodelistQuickEditDialog.confirmSave）；`FieldsTab.vue` 未用 confirmDelete 导入（lint error）；aCRF 一致性测试 ruff 格式。
- OEL 归档、worktree/分支清理、main 推送均已完成。

### Git Commits

| Hash | Message |
|------|---------|
| `c38e31b` | chore(merge): 合入前端重复规则收拢与访视多行默认值修复 |
| `340f1be` | chore(merge): 合入统一临时资源生命周期与流式上传 |

### Testing

- [OK] 主检出后端 1144 passed / 857 warnings；ruff format --check 151 文件全过
- [OK] 前端 node:test 915/915、vitest 26/26、lint 0 errors（prettier warning 既有基线）、build 成功
- [OK] TRL 分支合并前 1144 passed；SRC 分支合并前 1099 passed（后端）/915 node:test/26 vitest
- [未运行] 浏览器交互验证：隔离 CDP 启动被安全分类器以 Security Weaken / Expose Local Services / Credential Materialization 拒绝，未绕过；严格 parity 用存量 preview JSON + 新导出 DOCX 比对（20/20 cells、8/8 rows、1.0/1.0）
- [未运行] PyInstaller 冻结构建（设计声明为 frozen 模式差异，未执行构建）

### Decisions

- 竞态守卫最终裁定：全量落地（弹窗 op-context pinning + FieldsTab 身份门 + 3 回归用例）。过程历经 8 次树翻转（消息队列乱序 + 裁定反转），最终按磁盘批准态收敛；教训已入记忆 `teammate-instruction-ordering`：消息全部按序执行、反转裁定须显式取代、震荡 ≥3 次后只批一次终态。
- `backend/.claude/CLAUDE.md` 合并口径：服务 31（含新 3 叶子模块 + database_export_service）、测试 71 文件（69 test_*.py）。

### Status

[OK] **Completed**（两项任务已合入 main 并推送；worktree/分支已清理；任务已归档）


## Session 17: 设计器引用保留修复合入 main 并归档
<!-- trellis-session: v=2 fp=f670c829213af920 -->

**Date**: 2026-10-10
**Task**: 设计器引用保留修复合入 main 并归档
**Branch**: `main`

### Summary

表单设计器引用字段库字段保留实例样式，仅在共享定义 9 键真实变化时写入并确认；合入 main、归档任务、清理 worktree 与分支并推送。

### Main Changes

- 90f45e1: 候选水合只替换 9 个定义级键，未保存展示属性不再被覆盖；normalizeDefinitionPayload 归一后一致即 definition_operation none；影响确认与 PUT 共用冻结参数；候选目标阈值降为其他 ≥1 表单；撤销/重做按正向实际写入回放并保留结构键；保存期互斥锁定全部冲突入口
- 8c6493c: 根/前端模块 CLAUDE.md 变更日志与 component-guidelines 契约表 +11 行同步
- 2023d3b: 任务工件归档（prd/design/implement/verification/research）
- c40cb09: 合入 main 前端规则收拢与临时资源生命周期（frontend/.claude/CLAUDE.md 唯一冲突：VisitsTab/FieldsTab 描述取主线弹窗化版本，FormDesignerTab 描述保留本任务语义）

### Git Commits

| Hash | Message |
|------|---------|
| `90f45e1` | fix(designer): 引用字段库字段时保留实例样式并仅在共享定义实际变化时确认 |
| `8c6493c` | docs(spec): 同步设计器引用保留文档与前端规格 |
| `2023d3b` | chore(task): 归档设计器引用保留任务 |
| `c40cb09` | chore(merge): 合入前端规则收拢与临时资源生命周期 |

### Testing

- [OK] 前端 node:test 944 passed / vitest 26 passed（5 文件）/ lint 0 errors / build OK；覆盖率 100.00 与 98.09（基线 95.20/97.40）
- [OK] 后端全量 1144 passed（合入树复核，后端零改动）
- [OK] 浏览器（临时库 :8906，最终树）：保留大字号/默认、纯换绑零弹窗零共享写入、真实共享改名确认并传播、撤销重做不重写字段库

### Status

[OK] **Completed**

### Next Steps

- 2e1fb91 已推送 origin/main；生产多用户环境部署由用户自行执行

## Session 18: 波次 D backend-dedup 合入 main 并归档
<!-- trellis-session: v=2 fp=backend-dedup-2026-10-10 -->

**Date**: 2026-10-10
**Task**: 波次 D — 后端路由 / 迁移 / 排序去重（backend-dedup）
**Branch**: `refactor/backend-dedup` → `main`

### Summary

波次 D 最后一项 `backend-dedup` 完成：R1–R6 去重，唯一行为变化为 R1（项目批量删除空列表 / >500 → 422）。R4b 保留管理员自愈移入新服务、R4a 排序回填抽通用助手、R2 复制改名梯子收敛、R3 模板导入错误映射收敛、R5 OrderService order/sequence 共用实现、R6 内联模型迁入 schemas/；独立代码审查 + 安全审查通过，同步 main、合并、归档、清理 worktree 与分支。

### Main Changes

- `0f0789c`: 保留管理员自愈逐字移入 `services/admin_bootstrap_service.py::heal_reserved_admin_account(engine)`，`init_db()` 同位置调用；12 条特征测试锁定全部分支
- `cddb2e5`: `_migrate_add_order_index` 六段同构回填抽为 `_backfill_null_order` + `_ORDER_BACKFILL_TARGETS`（标识符仅取自该元组，成员断言拒绝未登记目标），cx 29→7
- `cda2bb3`: 新增 `services/unique_name.py::first_free_name`，收敛 11 处复制 / 导入改名梯子；后缀 / 编号位置 / 起始编号留在调用方
- `073abf4`: `import_template.py` 三处错误映射收敛为 `_template_import_error_response`（404 / 普通 400 / 结构化 400）
- `6c0c546`: `OrderService` order / sequence 平行方法共用按列参数化的私有实现，保留自愈与位移方向不对称
- `127c06f`: 共享 `schemas/project.py::ProjectBatchDeleteRequest`（`project_ids` 1..500），两个项目批删端点共用；空列表 / >500 → 422（唯一行为变化）
- `51d103e`: 25 个内联 Pydantic 模型逐字迁入 `schemas/`（新增 `admin.py` / `template_import.py`）；OpenAPI 组件数 102→102
- `f9bb2f1` / `34a63b4`: 规格与模块文档同步
- `32bdb66`: `test_project_import.py` 补打桩 `admin_bootstrap_service.get_config`（审查跟进）
- `b215e51`: 合入 main（两处文档变更日志冲突，均保留）；`b490e1f`: main 合并 `refactor/backend-dedup`

### Git Commits

| Hash | Message |
|------|---------|
| `0f0789c` | refactor(backend): 保留管理员账号修复逻辑移出迁移代码 |
| `cddb2e5` | refactor(database): 排序列回填迁移抽取通用助手 |
| `cda2bb3` | refactor(backend): 复制改名梯子收敛为通用助手 |
| `073abf4` | refactor(import): 模板导入错误映射收敛为一个函数 |
| `6c0c546` | refactor(order): sequence 排序方法与 order_index 方法共用实现 |
| `127c06f` | fix(api): 项目批量删除共用请求模型并限制 1-500 条 |
| `51d103e` | refactor(schemas): 触碰路由的内联模型迁入 schemas |
| `f9bb2f1` | docs(spec): 后端去重后同步数据库规格与改名梯子说明 |
| `34a63b4` | docs: 同步后端去重后的模块文档与变更日志 |
| `32bdb66` | test(import): 补打桩 admin_bootstrap_service 配置命名空间 |
| `b215e51` | Merge branch 'main' into refactor/backend-dedup |
| `b490e1f` | Merge branch 'refactor/backend-dedup' |

### Testing

- [OK] 后端全量（合并树）1210 passed / 0 xfailed；`ruff format --check .` 167 files clean；`git diff --check` clean
- [OK] `class BatchDeleteRequest` grep 唯一命中 `schemas/__init__.py:9`；`heal_reserved_admin_account` 仅新模块定义 + `database.py` 导入 / 调用
- [OK] 前端 diff 相对 main 为空（无需 Haiku 前端审查）
- [OK] 独立代码审查（Sonnet 只读）：仅两处发现——设计明确排除的两处梯子（保持不动，非缺陷）+ `test_project_import.py` 打桩命名空间（已修 `32bdb66`）
- [OK] 独立安全审查（Sonnet 只读，R1/R4b）：CLEAN，无 Critical/High/Medium

### Decisions

- R2 保持 `docx_import_service` 表单名梯子与 `project_import_service._resolve_import_name`（先试原名）不动：design.md R2 显式排除，形状不同
- 批删 409 预检的 project 端点不加入跨栈契约 §14（该节只描述四个子资源端点）

### Status

[OK] **Completed**

### Next Steps

- 未推送（用户仅授权本地提交与合并）；生产部署由用户自行执行
- 波次 D 四项（legacy-cleanup / backend-format / export-layer-cleanup / backend-dedup）全部合入 main


## Session 19: 导入Word向导拆分（app-word-import-split）
<!-- trellis-session: v=2 fp=ee52c51641ea9b4b -->

**Date**: 2026-10-11
**Task**: 导入Word向导拆分（app-word-import-split）
**Branch**: `main`

### Summary

App.vue 的 Word 导入向导外移为 WordImportDialog.vue + useWordImport.js，新增 useDesignerFormSelection 就绪桥，前端套件与文档/规格同步，已合并 main 并推送

### Main Changes

- 新增 WordImportDialog.vue（v-model + 可空 projectId）与 useWordImport.js（上传/AI 复核轮询/建议接受/执行导入，逐次调用持有状态）
- App.vue 仅保留入口与可见性开关，resetSessionState 关闭向导；删除 20×50ms 盲等
- 新增 useDesignerFormSelection.js 就绪桥，卸载后迟到的 AI 响应不再写状态或续排
- 文档与规格同步：根/前端 CLAUDE.md、index.json、跨栈契约 §4/§9、frontend spec 新增就绪与生命周期测试契约

### Git Commits

| Hash | Message |
|------|---------|
| `02eff57` | fix(frontend): 导入后打开设计页改为等待设计器就绪再选中表单 |
| `f1f7379` | refactor(frontend): 导入Word向导从 App.vue 拆分为 WordImportDialog 组件与 useWordImport |
| `8a486bb` | fix(frontend): WordImportDialog 注入 refreshKey 时提供默认值 |
| `4be74c1` | test(frontend): 补齐导入Word向导生命周期与宿主 v-model 往返测试 |
| `98bc154` | docs(frontend): 同步导入Word向导拆分后的模块说明与测试索引 |
| `47ac218` | docs(spec): 沉淀异步组件就绪与导入向导生命周期测试契约 |
| `fd97dd6` | docs(frontend): 回填导入向导拆分的终检结果与验证限制 |
| `d9056df` | Merge branch 'refactor/app-word-import-split' |

### Testing

- [OK] node:test 944→954；vitest 组件 5 文件/26 例→6 文件/50 例；lint 0 errors（3546 warnings 基线持平）；build 4.12s；后端 pytest 1210 passed
- [OK] 两处修正均 RED→GREEN：refreshKey 注入默认值、卸载后迟到成功/失败响应不写状态；卸载守卫经隔离 /tmp 副本变异验证
- [OK] 本地 CSS 作用域差异探针：无新增选择器丢失；实机浏览器验收因临时测试凭据策略被拦截而未运行

### Status

[OK] **Completed**

### Next Steps

- visits-preview-split 等 designer-split 合入 main 后重新核实并执行；届时可复用 DesignerAcrfAnnotation
- 依赖审计：基线 npm ci 报 13 项漏洞（11 high），外部 audit 详情仍被权限拦截，需另行授权的私有 advisory 查询或升级任务
- 实机浏览器验收（上传→预览→执行→跳转设计页）仍待可用隔离凭据后补做，不能由本地 happy-dom 探针替代


## Session 20: 设计器拆分（designer-split）：预览模板与 aCRF 注释组件抽出并合入 main
<!-- trellis-session: v=2 fp=2e6bd352682fe45c -->

**Date**: 2026-10-12
**Task**: 设计器拆分（designer-split）：预览模板与 aCRF 注释组件抽出并合入 main
**Branch**: `main`

### Summary

FormDesignerTab.vue 的 aCRF 注释标记与 Word 预览模板抽出为无状态子组件，父组件保留状态/缓存/保存撤销/会话，已合入 main 并推送、归档

### Main Changes

- 新增 DesignerAcrfAnnotation.vue（133 行，per-marker 展示组件，pointerdown/reset 事件）与 DesignerWordPreview.vue（577 行，单 word-page 模板，父渲染两次 scope=main/designer，6 数据 props + 14 个函数闭包经 v-bind 透传）
- FormDesignerTab.vue 5985→4548 行（约 −24%）；父 script 差异仅 4 个 import hunk、previewHandlers 对象与删除 cumRatio/getRowHeightStyle 两个纯助手
- 8 个注释调用点、25 处 scope 替换（每块 24 getResizer + 1 normalFillChars）、9 个样式块/12 选择器全部随迁；getRowResizer 仍两参共享行缓存
- 新增测试：designerPreviewSplit.test.js（10 守卫）+ DesignerAcrfAnnotation.spec.js（8 例）+ DesignerWordPreview.spec.js（18 例）；6 个既有源码测试重指向新组件，paneSplit 未动
- 规格与文档：component-guidelines.md 新增 Stateless Word-Preview Extraction 场景、cross-stack-contracts §5/§6 同步；根/前端 CLAUDE.md、index.json、README 中英、changelog 归档同步

### Git Commits

| Hash | Message |
|------|---------|
| `6a34721` | refactor(designer): 抽出 aCRF 注释标记组件 |
| `8956090` | refactor(designer): 两套 Word 预览模板合并为 DesignerWordPreview |
| `b434ff0` | chore(merge): 同步主线导入向导拆分并复验设计器 |
| `cd0488d` | docs(spec): 记录设计器预览拆分约定 |
| `ecbcd6d` | docs(frontend): 同步设计器拆分文档 |
| `e317a2e` | Merge branch 'refactor/designer-split' |
| `54fd5fa` | chore(task): 归档设计器拆分任务 |

### Testing

- [OK] node:test 944→964（+10 designer），vitest 26→76（+26 designer）；lint 0 errors / 2884 warnings；build 3.94s；后端 pytest 1210 passed / 0 xfailed / TOTAL 87%（后端零改动）
- [OK] 独立等价证明：AST 语义比较 NONE、编译渲染 token 比较 IDENTICAL（两旧块），SHA256 产品哈希一致，负向变异矩阵均被捕获
- [OK] 浏览器 QA：baseline/baseline2/final 各 24 张截图逐字节一致，5/5 行为往返（注释拖拽、快改、列宽、行高、字典快速新增），console 0 错误；parity 报告与冻结基线字段级一致

### Status

[OK] **Completed**

### Next Steps

- 严格预览/导出 parity 仍为 73/79=0.924（6 项既有失配，非本次引入），未达成 1.0 目标；unified 预览分支 UI 不可达（挂载测试+双证明覆盖）；前端无数字覆盖率（未安装插件）
- visits-preview-split 可复用 DesignerAcrfAnnotation.vue；合入后 main=e317a2e（归档前），归档提交 54fd5fa


## Session 21: 访视预览弹窗拆分（visits-preview-split）
<!-- trellis-session: v=2 fp=303a9b39e1e17531 -->

**Date**: 2026-10-12
**Task**: 访视预览弹窗拆分（visits-preview-split）
**Branch**: `main`

### Summary

访视预览弹窗外移为 VisitFormPreviewDialog + useVisitPreviewAnnotation，修复 F1 四项预览缺陷与评审 F2；全门禁绿，QA 7/7，已合并 main 并归档

### Main Changes

## 交付内容

- 拆分 `VisitsTab.vue`（1545 → 552 行）：预览弹窗外移为自持权威 `FormResponse` 的
  `VisitFormPreviewDialog.vue`（796 行）+ 每次调用独立的注解胶水
  `useVisitPreviewAnnotation.js`（126 行）；父组件只剩开关桥（`showFormPreview` /
  `formPreviewFormId` / `openFormPreview`）与一个无条件挂载的弹窗实例。
- 修复 F1（四项预览缺陷）：打开路径改为 flush → `cachedGet('/api/projects/{pid}/forms')`
  解析权威表单 → `cachedGet('/api/forms/{id}/fields')`，单一请求序号；备注 aside、显式纸张
  方向、表单域注解、持久化字段偏移首开全部生效（拆分前 RED 4/4 → 拆分后 GREEN 4/4）。
- 评审轮 F2 修复：`projectId` 由按值捕获改为 ref（`toRef(props, …)`），消除项目程序化切换
  后注解 target 携带旧项目 id、缓存失效打偏的回归；另补项目切换 / 卸载两条生命周期用例。
- 测试：新增 `visitPreviewSplit.test.js`（9）、`VisitFormPreviewDialog.spec.js`（22）、
  `visitsPreviewIntegration.spec.js`（4，F1 探针保留转正）；8 个源码读取型测试文件 16 处
  重指向 + 1 处 DELETE/REPLACE（均给出等价替代）。
- 文档：根 / frontend 模块 `CLAUDE.md`、`.claude/index.json`、README 中英测试清单、
  `claudemd-changelog.md`；spec：`component-guidelines.md` 新场景 + `cross-stack-contracts.md`
  §5/§6/§7 归属更新。

## 验证

- node:test **973/973**（合并后 main 复跑）、vitest **10 文件 / 102 例**、lint 0 errors /
  2675 warnings、build 通过、backend pytest **1210 passed**。
- 浏览器 QA（任务内 harness，baseline `0d111a1` vs 分支树，同一 seed）：行为断言 final
  **7/7 pass / 0 known-red**；baseline↔final 差异逐项归属 D8，console / 网络 0 错误 0 失败；
  parity 无预览 JSON 可抽取，记录 not-run（未伪造）。
- 变异矩阵 (a)–(e) 全部咬合（(e) 组合变异由 lead 直接复核确认）；单点缓存别名变体记为
  已声明残留（verification.md §3）。

## 备注

- 两个独立评审（V2c-check sonnet 只读 + 沙箱变异、V2d-review haiku 只读）未发现运行时缺陷；
  F2 为其中唯一真实回归，已修复并补守卫。
- 归档 28 文件（含 12 张 QA JPEG 证据与 harness 脚本）随独立 `.trellis/` 提交入库。


### Git Commits

| Hash | Message |
|------|---------|
| `b8575cc` | refactor(frontend): 访视表单预览弹窗拆分并修复预览数据来源 |
| `6cb035c` | docs(frontend): 同步访视预览拆分文档 |
| `10722cb` | docs(spec): 记录访视预览弹窗拆分约定 |
| `a4aaaf9` | Merge branch 'refactor/visits-preview-split' |
| `0c86b1c` | chore(task): 归档访视预览弹窗拆分任务 |

### Status

[OK] **Completed**

## Session 22: 文档单一来源与过时内容清理（docs-sync）

**Date**: 2026-10-13
**Task**: 文档单一来源与过时内容清理（10-08-docs-sync，整改树 Wave F 收尾）
**Branch**: `docs/docs-sync` → 合入 `main`（`ecffbd3`）

### Summary

跨栈契约正文收敛为唯一来源；手写文件计数清除；`index.json` 清单与文件系统一一对应；
三份 CLAUDE.md 的变更日志统一并入归档。纯文档变更，无代码测试。

### Main Changes

- **R1 契约单一来源**：根 `.claude/CLAUDE.md` 的 `## Cross-Stack Contracts`（9,319 字符、
  13 条正文）改为 14 条 `§N` 指针（文件对锚点 + 指向
  `.trellis/spec/guides/cross-stack-contracts.md`）；后端模块删去纯复述行（列宽常量、
  fixture、parity、复选框）改为 §1/§5/§8 指针，三条 Development-Conventions 同步清单
  收缩为 §7/§6/§8 指针；前端同样处理 §1/§3/§5/§8。保留全部 UNIQUE/NO-SPEC 行
  （`useSortableTable.js`、localStorage 键语法、`.wp-form-title` 句、`snapToGrid`/`tcMar`
  机制、模板导入 OID、导出错误语义、表单复制契约）。
- **R2/R7 `index.json`**：补齐 5 个包标记 `__init__.py`，修复 2 处排序颠倒
  （`services` 的 `database_export_service.py`、`deploy.important_paths`），version
  1.4.2→1.4.3，timestamp→2026-10-13。18 个清单逐一与文件系统对账（0 缺 0 多），
  4 处排序例外有文档依据（`entry_files` 主入口在前、`commands` 工作流序等）。
- **R3 计数清理**：mermaid 9 个计数标签、Module Index 2 个 Tests 单元格、模块 Core
  Directories 各 6/4 处括号计数、4 处组件行数、README 中英各 2 句测试文件计数全部改为
  不计数表述；保留阈值/版本/历史数字（40k、`ruff==0.16.10`、JWT 60 分钟、
  `month=30`/`year=365`、changelog 叙事）。
- **R4 变更日志收敛**：后端 42 条 + 前端 59 条模块级 Change Log **逐字**并入
  `.context/history/archives/claudemd-changelog.md`（74→187 行，仅去重 2 条字节相同项并留
  注记），模块文件改为指针段；归档头部过时的「43 条」计数改为无计数溯源说明；根文件保留
  单行索引并新增本任务一行。
- **R5 收尾扫描**：路径/命令/README 一致性全量复查，另修出 4 类既有漂移——前端与 spec 的
  `apiUrl()` 绕过站点计数（9→11，漏 `OrganizationManagementView.vue`）、后端
  `repositories` 描述中的「field instances」（无此模块）、根文件「`.gitleaks.toml` 随 CI
  删除」句（实为删除后同日恢复供 pre-commit 使用）、三份 CLAUDE.md 的 `Last updated` 日期。
- **D8/D9 spec**：`cross-stack-contracts.md:62` 交叉引用 §12→§13；§1 补「CJK 码点范围属于
  契约」说明；§9 绕过站点清单更正为 eleven call sites（跨六个组件）；Tests Required 表两个
  示例测试路径改为真实文件。`git-and-tooling-conventions.md` 新增 §6
  「Change Log Convergence」（原 §6 顺延为 §7，并修掉指向旧编号的自引用）。
- **D5 模块清单**：两个 `## Related File List` 表改为指向 `.claude/index.json`
  （11 处漂移漏项一并消除；被删文件名均在正文或 index.json 中可查）。

### 验证（R6：纯文档变更，以字数/链接/路径检查 + diff 复核代替测试）

- 五项探针全 PASS：`reconcile_index`（18 清单 + 5 标记，0 缺 0 多）、`scan_order`
  （0 未解释颠倒）、路径检查（678 in-scope token 全解析）、spec § 交叉引用 + 锚点、
  `verify_fold`（101 条逐字在档、归档前缀字节不变）。
- 归档完整性：`git diff --numstat` = `+115/−2`，删除的仅 3–4 行头部；前缀与 HEAD 逐字节一致。
- 根文件字节数 40,921 → 35,377（限 40,000）；两模块文件合计 −111KB 而归档 +103KB
  （叙事是搬移而非删除）。
- 独立对抗式验证 workflow（5 代理 / 60 项）：46 CONFIRMED / 5 REFUTED / 9 PARTIAL；
  据其发现修 6 处（含 spec 侧补回 CJK 码点范围契约句）。Haiku 只读审查 3 项 OK +
  3 项 LOW 全修。两次评审后修复项均回归探针复跑通过。
- 实际运行的两个测试：`portDefaults.test.js` 4/4、`wordPageGeometry.test.js` 7/7
  （唯一读取本次改动文档的测试）；未运行其余测试套件，理由已写入 `verification.md`。

### Git Commits

| Hash | Message |
|------|---------|
| `f2cfe23` | docs(docs): 收敛跨栈契约单一来源并清理过时计数 |
| `f77a124` | docs(spec): 修正跨栈契约交叉引用并记录变更日志收敛约定 |
| `68dda42` | Merge branch 'main' into docs/docs-sync |
| `ecffbd3` | Merge branch 'docs/docs-sync' |

### Status

[OK] **Completed** — 已合并 `main` 并推送 origin；worktree 与分支已清理。

## Session 23: 字段拖拽落点修复（designer-field-drag-offset）

### 完成内容

- 修复 `FormDesignerTab.vue` 原生字段拖拽落点偏移：`onDrop` 改为按字段 ID 在
  `sortFormFieldsByOrder` 统一可见逻辑顺序中定位目标，`commitFieldDropAtBoundary`
  以 `insertIndex = boundaryIndex - (srcIdx < boundaryIndex ? 1 : 0)` 换算插入边界；
  新增 `onDropAtListEnd` 显式末尾落点（`.ff-drop-end`），同位/相邻/自身落点零请求零历史。
- 附带根因修复：行内批量选择框改 `:model-value` 布尔绑定 + `toggleFieldSelection`
  （消除 el-checkbox 数组 modelValue prop 类型警告，键盘空格共用）；挂载测试门禁
  「任何 Vue 警告即失败」要求修根因而非消音。
- 新测试：`tests/designerFieldReorder.test.js`（21 例行为测试，真实函数 bind 提取执行）
  与 `tests/component/FormDesignerFieldReorder.spec.js`（3 例真实挂载）；更新 4 个既有
  源码契约断言文件（onDrop→commitFieldDropAtBoundary 契约迁移 + 新接线锁定）。
- 文档同步：README.md / README.en.md 表单设计条目、`frontend/.claude/CLAUDE.md`
  FormDesignerTab 描述、`.claude/index.json` 测试索引。
- 浏览器验收（一次性后端 :8901 + 无头 Chrome，凭据经用户授权生成）：首次向下拖、
  向上拖、末尾落点+高亮、相邻 no-op 零请求、首位落点、撤销回放、刷新重开持久化、
  真实新增保存后拖动，8 项全通过；POST 逐笔核对 `{ordered_ids}`。

### 关键事实

- RED：16 失败 / 5 对照通过（与规划会话复现表逐字一致）；GREEN：21/21。
- 全量回归：node:test 995/995 + vitest 118/118；lint 0 error（+12 条测试文件风格警告）；
  build 通过。
- 测试 harness 教训：提取组件函数需「依赖形参前置 + .bind()」，保持组件内部调用签名；
  旧/新形参名差异（targetIdx/targetId）由 functionParams 动态解析。
- 应用 CSP `default-src 'self'` 阻止页面跨端口 fetch 辅助服务（非代理问题）；
  `localhost` 走 ::1 而后端听 0.0.0.0，浏览器验收一律用 `127.0.0.1`。
- 遗留：`.trellis/spec/guides/cross-stack-contracts.md:114-133` 排序接口示例仍与实际
  `{ordered_ids}`/HTTP 204 冲突，留作独立规范纠正改动。

### Git Commits

| Hash | Message |
|------|---------|
| `4681b07` | fix(designer): 字段拖拽按插入边界落点并新增末尾落点 |
| `f2580d3` | chore(task): 归档字段拖拽落点任务并记录实施决策 |

### Status

[OK] **Completed** — 待合并 `main` 并重启本地 8888 服务供用户人工测试。


## Session 24: 访视修改后跨实例刷新同步修复
<!-- trellis-session: v=2 fp=a8f43b7cd76f1ba6 -->

**Date**: 2026-10-15
**Task**: 访视修改后跨实例刷新同步修复
**Branch**: `plan/visit-flow-refresh`

### Summary

修复访视信息保存后已挂载的访视流程实例不刷新：reloadVisits 在权威本地重载后递增共享 refreshKey，copyVisit 接入同一等待边界；新增双保留实例 vitest 回归（RED→GREEN）与项目级 PUT 真实缓存控制用例；npm test/lint/build 全绿；一次性后端 + headless 浏览器实机走查 AC1/AC2/AC3/AC6 通过（截图在 /tmp/visit-flow-e2e-rxKy/evidence/）。发现既有 Sortable.destroy 陈旧 tbody 竞态（未修，已记入记忆）。
## Session 25: 字典快编影响提醒改为仅多表单时弹出
<!-- trellis-session: v=2 fp=4ccdc8fe48bebcdf -->

**Date**: 2026-10-15
**Task**: 字典快编影响提醒改为仅多表单时弹出
**Branch**: `plan/codelist-impact-multiform`

### Summary

前置 10-14 合并后同步基线 b909ca5 并激活任务;TDD 修复共享弹窗 CodelistQuickEditDialog.confirmSave 的影响提醒谓词(refs.length → countDistinctForms(refs) > 1,复用 fieldReferenceImpact.js 同表单合并口径),新增 7 用例阈值套件并将 5 处单表单影响 fixture 升级为双表单;全量前端 137/137、相关 node:test 112/112、lint/build 通过,浏览器实测通过;README×2 与 frontend 模块文档同步。

### Git Commits

| Hash | Message |
|------|---------|
| `9612205` | fix(visits): 保存访视后广播刷新信号同步访视流程实例 |
| `8b76b8e` | fix(frontend): 字典快编影响提醒仅多表单时弹出 |

### Status

[OK] **Completed**


## Session 26: 表单 OID 徽章去前缀并统一红框样式
<!-- trellis-session: v=2 fp=f38d691b95a31b4f -->

**Date**: 2026-10-15
**Task**: 表单 OID 徽章去前缀并统一红框样式
**Branch**: `worktree-form-title-oid-style`

### Summary

FormPreviewOid 纸面标题徽章改为仅插值 displayCode（去 OID: 前缀，值内字面 OID: 透传），经 buildAnnotationStyle 键过滤注入 4 个装饰变量实现与字段注记一致的红框（#c00000 边框/文字不透明、rgba 25% 底色、2px 圆角、border-box），保留文档流布局/10.5pt 字号/overflow-wrap；三套挂载测试前缀断言改纯值并新增字面透传用例，acrfViewToggle 新增红框装饰源码契约（注释剥离后负向断言）；vitest 145 全绿、lint 0 errors、build 通过；隔离环境浏览器实测全矩阵（主/全屏/访视预览、eCRF/aCRF、简明/空值、纵/横向换行与 4.8cm 保留区、明暗主题、计算样式与字段注记一致），凭据生成经 AskUserQuestion 授权。

### Git Commits

| Hash | Message |
|------|---------|
| `73e1597` | feat(frontend): 表单 OID 徽章去前缀并统一字段注记红框样式 |

### Status

[OK] **Completed**

## Session 27: 赛美斯 OID 长度限制（保存门禁+录入 maxlength）
<!-- trellis-session: v=2 fp=6bb35f7372320672 -->

**Date**: 2026-10-16
**Task**: 赛美斯数据库手工 OID 长度限制
**Branch**: `task/saimosi-oid-limit`

### Summary

赛美斯项目下字段 OID ≤8 位、表单 OID ≤10 位双层限制：保存门禁 editedOidLengthError（与基线值比较判定人工修改，未改动的系统生成/历史/复制默认值豁免，FIELD_/FORM_ 前缀形态不豁免；设计器候选绑定基线取 candidateOid 与 isCandidateRebind 判定同源，草稿取 __labelOidSeed 创建态快照，标签/日志行设计器内豁免）+ 录入层条件 maxlength（oidMaxLength，8/10，五处 OID 输入含 el-autocomplete 透传，程序化预填不受影响，其他项目不渲染）。TDD 先红后绿：策略套件 10 例 + 真实挂载 16 例（含 autocomplete 真实候选挑选→纯换绑 PUT→手输超长被拒）；全量 node:test 1007 / vitest 161 / lint 0 errors / build ✓；后端兼容 125 ✓；真机冒烟 7 场景全过（throwaway 环境 DB 级零写入验证，凭据经用户明确授权；el-tabs 渲染全部面板致无可见性过滤的按钮查询命中隐藏表单——假成功教训已入记忆）；用户浏览器实测确认后收尾。

### Git Commits

| Hash | Message |
|------|---------|
| `826b00f` | feat(frontend): 赛美斯项目 OID 长度限制（保存门禁+录入 maxlength） |
| `abe82bd` | docs: 同步赛美斯 OID 长度限制功能说明 |
| `a2dbbdd` | docs(spec): 沉淀赛美斯手工 OID 长度限制契约 |
| `4bf0c80` | chore(task): 归档 saimosi-oid-limit 任务 |

### Status

[OK] **Completed**


## Session 28: weekly-ai-release 每周 AI 辅助源码发布自动化
<!-- trellis-session: v=2 fp=78a8629ad7f2b2e9 -->

**Date**: 2026-10-16
**Task**: weekly-ai-release 每周 AI 辅助源码发布自动化
**Branch**: `task/weekly-ai-release`

### Summary

实现默认关闭的每周发布链：workflow+独立CLI（净变更判定/限长密钥扫描AI载荷/封闭schema决策/原子main+tag推送/待恢复恢复），独立评审1C3M9Minor全修复，后端1375 passed、新模块覆盖91%；未配置密钥未启用发布

### Git Commits

| Hash | Message |
|------|---------|
| `2afce01` | feat(release): 新增每周 AI 辅助源码发布自动化（默认关闭） |
| `f53e7b7` | docs(release): 同步每周发布自动化文档、模块索引与双语 README |

### Status

[OK] **Completed**

## Session 29: weekly-release 线上三轮修复与 dry-run 全链路通过

**Date**: 2026-10-16
**Task**: weekly-ai-release 后续线上验证（任务已归档，未新建 Trellis 任务）
**Branch**: `task/release-*`（三轮短命修复分支，均已合并 main 后删除）

### Summary

真实 GitHub Actions 验证暴露并修复三个缺陷：depth-1 检出无标签（三作业 checkout 改 fetch-depth: 0 + fetch-tags: true）、0.4.0 首次积压摘要超预算（AI 载荷总预算 64→256KiB、差异 48→128KiB）、validate 作业依赖未装即运行 CLI（httpx 延迟导入至唯一使用点 _post_once + sys.modules 置 None reload 回归测试）；第四轮 run 38860465507 全绿，真实 AI 消费 256KiB 载荷判定 minor→0.5.0，validate 全量云端门禁通过，dry_run 发布作业跳过。聚焦套件 166 passed、模块覆盖 91%。远端配置：三项 RELEASE_AI_* 进 Variables、仅 API_KEY 进 Secrets；WEEKLY_RELEASE_ENABLED 仍默认关闭，真实发布待运营者显式启用。

### Git Commits

| Hash | Message |
|------|---------|
| `066d864` | fix(release): 检出完整历史与标签，修复基线标签无法解析 |
| `53c09bb` | fix(release): 放大 AI 载荷预算至 256KiB，适配首次发布积压 |
| `229afe0` | fix(release): 延迟导入 httpx，修复 validate 作业依赖未装即运行 CLI |

### Status

[OK] **Completed**


## Session 30: 模板导入后立即展示新表单并保护草稿
<!-- trellis-session: v=2 fp=7691f83c93e631b9 -->

**Date**: 2026-10-16
**Task**: 模板导入后立即展示新表单并保护草稿
**Branch**: `fix/template-import-refresh`

### Summary

模板导入成功后通过响应新增 imported_form_ids 经既有就绪桥自动选中首个新表单；修复共享刷新先清草稿与程序化选中双重确认两个连带缺陷；用户人工测试通过后完成收尾归档。

### Main Changes

- 后端 ImportExecuteResponse 以 default_factory 追加 imported_form_ids：目标项目实际新建行 id、创建顺序、零导入为空列表
- 前端 executeImport 捕获目标项目并在成功后 clearAllCache、refreshKey++、requestFormSelection 首个 id；迟到成功不跨项目选中，展示失败与导入失败分别提示
- FormDesignerTab 刷新 watcher 在草稿、草稿保存、撤销重放、拖拽排序期间跳过 loadFormFields；selectFormById 改为先守卫选择后同步表格高亮，消除双重未保存草稿弹框

### Git Commits

| Hash | Message |
|------|---------|
| `a539ad3` | fix(import): 模板导入后立即展示新表单并保护草稿 |
| `7a02d53` | docs(task): 记录模板导入修复验收与选择刷新契约 |

### Testing

- [OK] 后端 pytest 全量 1383 passed、覆盖率 87%；新增 test_template_import_selection.py 6 例
- [OK] 前端 npm test 1007 node:test + 171 vitest 通过；新增 TemplateImportSelection.spec.js 10 例真实挂载
- [OK] 真实 Chromium 加模拟 API 验证导入即显、单次取消保留草稿、单次丢弃切换；lint 0 errors、build 通过

### Status

[OK] **Completed**

### Next Steps

- 已推送 main 并归档；本地服务已由用户停止，需要时按 local-serve-restart-recipe 重启


## Session 31: 单表单横向表格限制验收与收尾
<!-- trellis-session: v=2 fp=58f3d8234ba3ea68 -->

**Date**: 2026-10-27
**Task**: 单表单横向表格限制验收与收尾
**Branch**: `feat/single-table-guard`

### Summary

完成横向表格编辑守卫、局部回退与删除撤销原子恢复；隔离浏览器及8888用户验收通过，任务已归档。

### Main Changes

- 前后端共享区块计数与渐进修复策略，导入和整表复制保持兼容。
- 单删/批删撤销共用restore-batch，补齐归属校验、整批回滚与历史ID重映射。
- 独立只读审查PASS，所有有效建议已处理；代码、上下文历史和跨栈规格独立提交。
- 用户已授权main集成、推送和临时实例/任务树清理；另行确认保留基线依赖并调整其一个软链接，备份与日志保留。

### Git Commits

| Hash | Message |
|------|---------|
| `130fb0c` | feat(forms): 限制单表单横向表格并原子恢复删除字段 |
| `c7727ab` | docs(context): 记录单横向表格限制验收归档 |
| `c998655` | docs(spec): 记录单横向表格与原子恢复契约 |

### Testing

- [OK] 后端全量1432 passed；覆盖86.9588%（基线86.7557%，未下降），守卫100%、恢复98.97%。
- [OK] 前端串行npm test -- --maxWorkers=1：1046 node + 188 mounted passed；lint 0 errors / 2720 warnings。
- [OK] 7个Python文件格式检查通过；构建、gitleaks、真实隔离浏览器和8888部署复核通过；用户实测通过。
- [OK] 默认并发测试仍有既有间歇波动；依赖审计0 Critical/12 High/1 Moderate/1 Low未修复，未改依赖或弱化测试。

### Status

[OK] **Completed**

### Next Steps

- 无待修复的本任务验收项；默认并发波动与既有依赖告警保留为独立后续事项。


## Session 32: OID 自动大写验收与时钟回拨排障收尾
<!-- trellis-session: v=2 fp=f5a2d0d750e09f85 -->

**Date**: 2026-10-28
**Task**: OID 自动大写验收与时钟回拨排障收尾
**Branch**: `feat/uppercase-oids`

### Summary

OID 大写功能已由用户在8888验收；独立记录测试宿主时钟回拨机制、最小公共测试环境修复与全量复验。工作提交和任务归档已完成，随后按既有授权合并并推送main、清理本任务工作树。

### Main Changes

- 九个输入及五类作者写入统一ASCII大写；保留历史/导入/快照、候选身份和选项自由文本；复制字段使用_COPY梯子。
- 实测宿主墙钟回拨1039ms并用独立ElButton复现丢点击；仅修公共测试Date.now，新增四条回归，未改业务、依赖或runner配置。

### Git Commits

| Hash | Message |
|------|---------|
| `2b82644` | feat(oid): 统一新建与手工编辑 OID 的大写规则 |
| `41a3a7d` | test(frontend): 防止宿主时钟回拨吞掉组件点击 |
| `7ae30c0` | docs(spec): 记录 OID 大写与组件测试时钟契约 |

### Testing

- [OK] 后端全量1472通过，覆盖8401/9623（约87.30%）；ruff177文件与diff检查通过。
- [OK] 前端定向62通过；全量串行和默认并发各1056 node:test+207组件测试通过；lint0错误/2720原有警告，构建通过。
- [OK] 初始独立R及最终时钟补丁只读审查无阻断；Bandit缺模块、前端聚合覆盖率与新增真实账号浏览器测试未运行。

### Status

[OK] **Completed**

### Next Steps

- 核对并备份main的14个相同部署覆盖，安全还原后快进合并，重建main前端并验证8888页面，推送main。
- 只移除已合并的feat/uppercase-oids工作树和分支；保留其他工作树、规划任务及外部部署备份/审计日志。


## Session 33: 受控MCP编辑验收与收尾
<!-- trellis-session: v=2 fp=d64118ea57143119 -->

**Date**: 2026-11-09
**Task**: 受控MCP编辑验收与收尾
**Branch**: `worktree-mcp-agent-tools`

### Summary

受控MCP十工具、属主审批和独立局域网验收通过；数值空精度显示0位，原文保留与真实提交门禁已闭环；本任务归档后记录合并前收尾交接。

### Main Changes

- 十个封闭工具经本地stdio适配器访问，按属主/项目/read或read_write授权；共享定义必须预览、属主审批后应用，私有Agent状态不进入导出/导入/复制。
- 两处数值渲染默认值从2改0，显式精度及单位不变、不回写NULL；AGE公式已写help_text但该属性不参与Word导出，未扩大备注导出或工具范围。

### Git Commits

| Hash | Message |
|------|---------|
| `6eefea69140b97a8f03165f80ae668d712c33b44` | feat(mcp): 新增受控表单编辑工具与属主审批 |
| `4964fa62c3986c8694cac0a0343062741f8a0685` | docs(spec): 同步受控编辑与数值显示契约 |
| `19905d271ddd3335b270fb844cc60e112921e9c1` | docs(context): 归档MCP开发决策记录 |

### Testing

- [OK] 后端 pytest tests --cov=src --cov=main --cov-fail-under=80：1658通过；总体10059/11390=88.314311%，Agent1566/1682=93.103448%，均不降低。
- [OK] 前端 node --test tests/*.test.js：1078通过；npm run test:component：20文件232通过；共享renderer行/函数覆盖不变、分支覆盖提高。
- [OK] 适配器 pytest agent_bridge/tests --cov=agent_bridge --cov-fail-under=80（BACKEND_PY明确指定）：62通过、0跳过，含真实stdio E2E；生产289/318=90.880503%。
- [OK] Ruff后端197文件、适配器真实钩子式10文件/目录11文件通过；npm run lint为0错误/2819既有警告；隔离输出构建通过。
- [OK] 真实桌面浏览器预览、真实aCRF导出及Windows HTTP验证通过，AGE整数占位符正确、恢复前后项目指纹一致；96份保留证据SHA验证通过。
- [OK] 原文62337字节前缀/hash、C20报告原文前缀、JSON/JSONL/链接及真实暂存区空白/脱敏密钥检查通过，工作与任务提交真实门禁均通过。

### Status

[OK] **Completed**

### Next Steps

- 按既有正式授权合并main并正常推送；停止仅已核实身份的5174测试进程，删除仅本任务已合并工作树和分支，保留所有/tmp证据及其他工作树。
- 不部署8888；旧工作树绝对路径MCP入口在清理后失效，后续仅按主目录agent_bridge/README.md重新配置，未擅自改客户端设置或安装主目录依赖。


## Session 34: Agent授权入口迁入设置与MCP入口恢复收尾
<!-- trellis-session: v=2 fp=d133cb2f7dc2725a -->

**Date**: 2026-11-10
**Task**: Agent授权入口迁入设置与MCP入口恢复收尾
**Branch**: `feat/agent-access-settings`

### Summary

「Agent 授权」入口从项目信息页迁入设置窗口「当前项目」行，复用原弹窗并在关闭设置、切换/删除项目、退出登录或会话过期时卸载并清除一次性令牌；按锁定文件恢复主目录适配器环境，本机 local 作用域登记 crf-editor（仅 ${VAR} 引用）；隔离浏览器与标准 MCP 验收通过，用户确认测试通过后收尾。

### Main Changes

- App.vue 设置窗新增「当前项目」行与「Agent 授权」入口（无项目禁用、管理员不显示），按需挂载一个 AgentAccessDialog，上下文结束即卸载；ProjectInfoTab 移除旧入口，弹窗与组合式函数未改。
- 新增 App/ProjectInfo 真实挂载测试与共享夹具 appTestHarness.js；四文件覆盖率 行98.07%/语句96.40%/函数97.98%/分支92.49%（基线 53.60/50.80/51.45/51.67），未改测试配置。
- README 中英、两份 CLAUDE.md、index.json、跨栈契约 §16 同步新宿主；agent_bridge/README 改为主目录 uv 环境 + local 作用域 ${VAR} 接线，删除把令牌写进配置的示例。
- 主目录 agent_bridge/.venv 按 requirements.lock 用 uv 创建（mcp 1.30.0 / httpx 0.27.2）；~/.claude.json 仅新增本项目 crf-editor 条目，其他 MCP、模型、代理、权限未改。

### Git Commits

| Hash | Message |
|------|---------|
| `52d8901` | feat(agent): 将授权入口迁入设置并更新MCP接线说明 |
| `9402d14` | docs(spec): 同步Agent授权入口宿主契约 |
| `a645ad1` | docs(context): 归档Agent授权入口决策记录 |

### Testing

- [OK] [OK] node --test tests/*.test.js：1080 通过；npm run test:component -- --maxWorkers=4：24 文件 347 通过；lint 0 错误，私有目录构建通过。
- [OK] [WARN] 默认并行 npm test 时 4 个未改动的设计器挂载用例在本机超过 5s（--maxWorkers=4 或 --testTimeout=30000 全过），未改配置。
- [OK] [OK] 适配器 pytest 62 通过、覆盖率 95.22%；git diff --check 干净；gitleaks 候选 23 文件与更新文档 3 文件 0 发现；提交门禁均通过。
- [OK] [OK] 隔离浏览器验收（回环 39577、私有库，桌面/390px × 浅色/深色）：禁用、按需加载、项目绑定、关闭/Esc/关设置卸载、切项目、退出、管理员隐藏均符合，控制台无错误。
- [OK] [OK] 标准 MCP：初始化、恰好十工具、仅见授权项目、大纲指纹两次一致、跨项目 GRANT_DENIED；claude mcp get 带变量 Connected，无变量与未知令牌均 Failed；用户确认测试通过。
- [OK] [NOT RUN] 独立审查（仅自审）；后端全量 pytest（本任务无后端改动）。

### Status

[OK] **Completed**

### Next Steps

- 可另立任务修复设置窗固定 560px：390px 窄屏下「修改密码」与「Agent 授权」需横向滚动才可见。
- 既有观察未修：Agent 访问窗口过期时间显示原始 ISO 格式；项目信息预设 Logo 降级慢一次按键；默认并行前端测试在本机易超时。
- 正式使用：在真实服务「设置 → 当前项目 → Agent 授权」发放凭据，导出 CRF_AGENT_API_URL / CRF_AGENT_TOKEN 后新开 Claude Code 会话。


## Session 35: 设置弹窗布局验收与收尾
<!-- trellis-session: v=2 fp=14233d55af571d36 -->

**Date**: 2026-11-10
**Task**: 设置弹窗布局验收与收尾
**Branch**: `feat/settings-dialog-layout`

### Summary

按确认方案完成账号/界面/项目与数据三卡设置，保留原业务与Agent生命周期；全前端1081项源码测试、359项组件测试通过，收尾复验37项接线与107项组件测试通过，App行覆盖率93.86%提升至98.33%，lint为0错误/2814告警、构建通过。独立审查无阻塞发现（最终用户名文字回归不在其快照内），隔离浏览器验收及用户8888实测通过。静态资源备份、更新和HTTP字节一致性验证完成；sudo重启因需密码被阻塞，不宣称完成。用户明确要求提交并收尾，任务已归档；后续按约定合并推送main、从main重建并仅清理本任务工作树，保留其他任务和外部证据。

### Git Commits

| Hash | Message |
|------|---------|
| `ca9dbb1` | feat(settings): 将设置重排为分组卡片布局 |
| `0380184` | docs(spec): 固化设置分组与二选一偏好控件契约 |
| `55a2d7b` | docs(context): 归档设置改版验收与决策记录 |

### Status

[OK] **Completed**


## Session 36: 删除AI复核功能并双重独立审查
<!-- trellis-session: v=2 fp=f4e39da74c50fcd5 -->

**Date**: 2026-11-10
**Task**: 删除AI复核功能并双重独立审查
**Branch**: `worktree-remove-ai-review`

### Summary

端到端移除 Word 导入 AI 复核：退役端点 404、遗留 ai_overrides/ai_* 参数固定 422 且不回显、确定性导入/截图对照/设置布局/Agent/MCP/每周发布保留；后端 1660 通过 88.99%，前端 1075+378 通过，双重独立只读审查 PASS；保留两项非阻塞测试不足，实际 Opus 路由未核实。

### Git Commits

| Hash | Message |
|------|---------|
| `da87e0e` | feat(word-import): 移除AI复核功能并拒绝遗留AI参数 |
| `a7ab6d8` | docs(spec): 固化确定性导入与退役AI写入契约 |

### Status

[OK] **Completed**


## Session 37: C1表单域编辑与组件补测提交收尾
<!-- trellis-session: v=2 fp=55e109325abdd58d -->

**Date**: 2026-11-15
**Task**: C1表单域编辑与组件补测提交收尾
**Branch**: `task/crf-c1`

### Summary

完成C1表单域编辑与授权组件补测，整体行覆盖率81.41%，独立审查PASS；代码和Trellis分开提交，C1已归档，未合并推送或启动下一子任务。

### Main Changes

## C1 交付与收尾

- 工作树 `/home/decade/crf-editor-c1`、分支 `task/crf-c1`；仅完成 `11-15-form-domain-authoring`，不启动下一子任务。
- 完全模式新增、编辑弹窗及设计器属性卡接入既有可空自由文本 `Form.domain`；非空文本保留大小写与空格，主动空白清空为 null，未改动更新省略 domain。复用保存、取消、脏状态和离开保护；不新增模型、迁移、API、标准库或标注几何。
- 项目提交 `c4ce7e2`：19 个代码/测试/文档文件；Trellis 契约和验收记录独立提交 `ea5a1ad`。归档提交 `02d53ce` 仅移动 C1 的八个任务文件并设置 completed，不计为本节工作提交。
- 归档位置 `.trellis/tasks/archive/2026-11/11-15-form-domain-authoring/`；实现、验收、Relay 和非阻塞意见原文保留。当前任务指针已清除。

## 验证证据与边界

- TDD：先确认缺失 domain 的 helper/真实挂载用例失败，再作最小前端实现。
- 主会话：`npm test -- --maxWorkers=1` 为 1076 node:test + 561 组件用例通过；八套新增行为测试为 158 项通过。
- 组件覆盖率：行 69.17%→81.41% (4986/6124)，语句 64.84%→76.87%，函数 68.71%→82.02%，分支 59.25%→67.90%。源文件集合及所有分母不变，无逐文件覆盖下降或排除/skip/警告压制。
- 主会话 lint 为 0 错误、2807 条既有警告，八套新增测试单独 ESLint 干净，build 通过。既有 Vite 表格嵌套警告未隐藏。
- 原 C1 后端 1683 项通过、覆盖率约 89% 且未下降；定向 CRUD/权限/真实 DOCX 测试通过。隔离浏览器验证保存重开、清空/取消/离线失败、基础模式隐藏、设计器/访视标注一致及桌面/窄屏布局；本轮补测未重复后端与浏览器运行。
- Word：初次整项目比对因只采集目标表单而范围不匹配失败；后续同名目标表单的两份导出比对通过，不宣称整项目 parity 通过。
- 新独立只读 R 返回 PASS，无阻塞；主会话验证审查前后 141 个文件哈希、Git 差异/状态和 HEAD 未变。R 仅静态审查并读主会话前端报告，未独立重跑命令或读取私有浏览器证据。
- 提交钩子的 gitleaks、空白与 Python 语法门禁通过；hook PATH 无 ruff 时自动跳过，主会话另用 backend venv 执行 `ruff format --check backend/tests/test_form_domain_authoring.py`，通过。任务 JSON/路径/官方 validate 通过，既有大规范注入截断警告保留并补读原文。
- 未运行：新增用例后的默认并行 npm test、全部新增管理流程真实浏览器 E2E、真实 54 表单资料、Word/WPS GUI、子路径浏览器部署、C4/C5 集成验收及生产/恢复操作。

## 保留意见与权限

- C4 应处理标注响应合并后未编辑旧 domain 可能被回写的并发风险；C1 不宣称并发安全。
- 五组非阻塞测试改进保留：项目 fixture 身份/死 mock、后置 spy、选中态、弹窗可见性、标题与断言对齐。未自动修复，Relay 修复轮次 0/2。
- Relay：一个原生后台 B，请求 sonnet，解析模型未暴露；耗时无可靠估计。新 R 请求 fable，自报系统标识 claude-fable-5-2，无独立解析遥测；B/R 用量及费用未暴露，无 fallback 或模型配置改动。
- 用户明确授权“提交然后收尾”。归档/日志使用脚本既有 --no-commit 参数，再创建符合约定的中文独立提交；没有更改脚本或配置，也未绕过 hooks。
- 未合并/推送 main，未删分支、工作树或临时证据，未启动 C4；未读取真实数据库、密钥或上传文件，未触碰生产服务或 8888。原隔离测试进程已按单独授权停止。
- 证据保留在 `/tmp/crf-c1-relay.fMagTU/`；原私有浏览器证据 `/tmp/crf-c1-validation.jA5odP/` 按用户选择保留，含临时敏感资源，不上传或提交。


### Git Commits

| Hash | Message |
|------|---------|
| `c4ce7e2` | feat(form): 补齐表单域编辑并完善组件回归覆盖 |
| `ea5a1ad` | docs(trellis): 记录C1验收与表单域状态契约 |

### Status

[OK] **Completed**

### Next Steps

- 等待用户另行授权后续合并/推送或C4；保留非阻塞意见、工作树与私有临时证据，不自动继续。


## Session 38: C4冲突保护提交收尾与遗留问题登记
<!-- trellis-session: v=2 fp=5734553f0069c0e3 -->

**Date**: 2026-11-16
**Task**: C4冲突保护提交收尾与遗留问题登记
**Branch**: `task/crf-c4`

### Summary

按用户授权提交C4、创建planning待办并归档；核心版本前置校验与显式冲突审阅完成，前端覆盖率门槛和默认并行超时仍未解决。

### Main Changes

- 产品提交b6c4a8f：十九个核心写入、数据库触发器、配对读取、显式审阅、原子撤销和本宿主写入链；保持Agent及导出边界。
- 独立待办11-16-edit-conflict-followups保持planning且未启动，登记额外审阅、覆盖率门槛、并行超时、格式警告和bandit未运行等F1–F6。
- 以06ced9f普通合并远端8ecc5a9的0.7.0版本号更新，未改依赖、runner或发布流程。只归档当前C4，其他任务与工作树保留。

### Git Commits

| Hash | Message |
|------|---------|
| `b6c4a8f` | feat(editor): 增加多会话保存冲突与草稿保护 |
| `9f8c933` | docs(trellis): 固化C4状态契约并记录遗留问题 |
| `4f2a51e` | docs(trellis): 补记合并树复验与并行测试超时 |

### Testing

- [OK] 合并树后端pytest --cov=src --cov=main：1756 passed，覆盖率89.2444%；ruff format --check通过。
- [OK] node --test tests/*.test.js：1109/1109；npm run test:component -- --maxWorkers=1：596/596（188.52秒）；npm run lint 0 errors/2919 warnings；npm run build通过。
- [FAILED / UNMET] 默认并行npm test两次分别3/9个5000ms超时；单进程统计覆盖语句/分支/函数/行79.74/70.89/84.44/84.41%，高于基线但语句/分支未达80%。详见待办F3/F4。
- [OK] 实际diff自审、安全检查、任务validate、diff --check、gitleaks及提交门禁通过。
- [NOT RUN / INCOMPLETE] 额外只读独立审查未返回可用报告后停止，不计作独立通过；bandit未安装未运行。
- [OK] 此前隔离浏览器验证包含双页冲突/取消/覆盖/第三次写入、旧撤销不重放、同页连续写入、外部变化仍审阅及390px窄屏；收尾没有重启浏览器或接触真实数据。

### Status

**部分完成：本地提交、C4归档和会话记录完成；远端推送被网络阻断，未宣称完整验收通过。**

- 本地main已于`9bb2f4e`合入经验证的C4；主工作区干净，文件树与已测试任务分支一致，待推送10个提交的gitleaks扫描无命中。
- 第一次push返回HTTP408；随后远端查询一度TLS异常。改为单次HTTP/1.1查询成功，确认远端main仍是`8ecc5a9`，未收到本次提交；第二次push仍被Connection reset by peer阻断。未强推、未改远端/仓库配置、未换发布方式。
- 按原授权继续本地清理；已合并提交完整保存在本地main，删除C4工作树/分支不丢失已提交内容。临时文件采用回收站方式，其他任务资源保留。

### Next Steps

- 网络恢复后重试 `git -C /home/decade/CRF-Editor -c http.version=HTTP/1.1 push origin main`，并查询远端main提交号确认；当前不能报告已同步。
- 后续另行审阅并授权11-16-edit-conflict-followups的技术方案后再启动；本次不实施遗留项。
- 生产服务、真实配置/数据库/上传文件和8888均禁止触碰；跳过生产构建、重启及上线验证。


## Session 39: 冲突保护遗留任务提交归档与问题转移
<!-- trellis-session: v=2 fp=c0d654b93750335d -->

**Date**: 2026-11-19
**Task**: 冲突保护遗留任务提交归档与问题转移
**Branch**: `docs/edit-conflict-followups-plan`

### Summary

按用户确认完成五批工作提交并归档11-16-edit-conflict-followups。归档是行政收尾：AC2-COPY/RELOAD限定功能通过，原总体AC2仍未勾选，原B2/2及执行偏离保留。新待办11-19-codelist-followups仍planning/未启动。本次不合并、不推送、不部署或删除工作区/分支。

### Main Changes

- 旧任务已移动至.trellis/tasks/archive/2026-11/11-16-edit-conflict-followups/，status=completed，completedAt=2026-11-19；归档提交b394fc5在工作提交之后，未混入产品代码。
- 产品/测试215a744、文档及已批准日志归档ff0d9c0、契约5eca89a、旧任务记录8b559fc均在docs/edit-conflict-followups-plan；新待办记录68cf1e3在独立docs/codelist-followups-plan。
- CL-1字典跨应用页签刷新和CL-2创建成功后的刷新失败反馈转入新待办；单位弹窗收尾LOW明确延期。新分支基于旧main，未来先核对并集成已接受基线，当前不实施。
- 保留既有签名密钥新生成、额外持久记忆写入自报及排障/证据偏离，不追认、不读取私有值、不自动回滚/轮换/清理。旧操作日志19995字符及已批准归档不变。

### Git Commits

| Hash | Message |
|------|---------|
| `215a744` | fix(editor): 修复本页修订连续性与重载复制竞态并补齐回归 |
| `ff0d9c0` | docs(editor): 同步冲突保护说明与已批准的操作日志归档 |
| `5eca89a` | docs(spec): 同步修订连续性与测试环境契约 |
| `8b559fc` | chore(task): 保留冲突保护验收证据与遗留转移记录 |
| `68cf1e3` | chore(task): 记录字典刷新反馈问题与延期单位弹窗项 |

### Testing

- [OK] 本次运行：task.py validate在归档前后均通过（各3条implement/check上下文）；大文件自动注入截断警告保留，不等于已完整自动读取。
- [OK] 本次运行：逐批精确暂存清单、git diff --cached --check和正常pre-commit通过；Gitleaks暂存区扫描无泄漏，三份暂存Python文件语法检查通过；条件ruff格式检查因PATH未发现ruff而跳过，未安装或绕过门禁。
- [OK] 本次运行：48项已接受源码/10项保护文件及最终清洁构建指纹核对通过；产品/测试保持冻结。前端1117node+923component、Core94、同64路径两模式覆盖四项>=80%且不下降及先前浏览器/后端证据均为已保存结果，本次未重跑代码测试/构建/浏览器。
- [NOT RUN] Bandit（缺工具）、新全量后端覆盖率/ruff、adapter stdio E2E和前端独立typecheck；没有新增依赖、配置、runner、凭据或生产8888访问。
- [FAILED COMMAND / VERIFIED OUTCOME] journal首次git add对忽略父目录返回1，但已部分暂存两份目标文件；外层命令链缺少失败短路，仍继续并产生9fd50ef。事后核对该提交恰含journal-1.md/index.md，无越界文件；后续仅以git add -u暂存这两份已跟踪文件，不重复生成会话、不扩大目录、不绕过提交门禁。

### Status

[OK] **Completed**

### Next Steps

- main未合并/推送；保留两工作区/分支和78个排除的覆盖率生成文件，后续合并、推送、删除或部署分别等待明确授权。
- 如继续新待办，先核对215a744等已接受提交，补齐详细方案和审批后再start；本次没有启动新任务。


## Session 40: 字典快捷新增刷新与会话保护验收收尾
<!-- trellis-session: v=2 fp=76f35adf93c94b42 -->

**Date**: 2026-11-20
**Task**: 字典快捷新增刷新与会话保护验收收尾
**Branch**: `docs/codelist-followups-plan`

### Summary

完成CL-1和双宿主CL-2的限定验收及本地提交归档，保留独立复审、15个浏览器场景证据和全部未闭合事项；未合并main、推送、部署或清理资源。

### Main Changes

### 本任务交付与授权

- CL-1：选项页保留挂载后，字段库快捷新增再返回时只局部重读，保留选择、未保存输入和其他编辑器历史；没有恢复新增时的全局刷新广播。
- CL-2：字段库与设计器均区分真实POST失败、创建已提交后读失败、成功读却不含新id及取消/离开；只绑定当前已验证结果，无自动重试。S1保护同目标编辑重开期间的旧种子，S2在首次等待前冻结描述，S3仅修正具名组件测试的局部API模拟。
- 用户明确要求“提交然后收尾”，并正式确认四批提交：产品95ca293、规范/任务记录7076d2e、当前任务归档、journal。归档使用现有--no-commit后独立中文提交；未修改脚本/配置，不添加归属尾注。
- 任务已归档至 `.trellis/tasks/archive/2026-11/11-19-codelist-followups/`，status=completed、completedAt=2026-11-20，活动任务指针清空。仅当前任务归档，其他8个规划任务不动。
- 原阻断修复计数2/2不重置，S1/S2/S3为三次单独批准的补充；按请求派发sonnet实施及fable只读复审，实际解析模型/usage/cost未暴露。A独立检查实际差异与真实命令结果，复审最终PASS，不将早先FAIL或B自报抹去。

### 验证证据及边界

- 此前A真实22道门禁通过：extended268、lifecycle23、node gate112；npm test为1117个node测试+981个组件测试；默认及单进程覆盖率各981通过。相同64源码路径的8次精确比例比较均不下降且四项≥80%：S7627/8639、B5715/7028、F2235/2488、L6554/7140。构建通过；lint0错误/2826警告；后端定向design104、Agent176通过。
- 隔离现有Windows Chrome/新资料目录/固定外置playwright-core1.65.1，真实临时后端及新数据库/随机普通用户；15个真实浏览器场景通过，关键截图已查看，含双宿主终态、引用读/快照保存挂起时同目标关闭重开、真实撤销条目和字段库草稿保留。未输出凭据或访问真实数据库/生产8888。
- 浏览器报告22的累计读数统计口径错误另存勘误：返回选项时已断言1次GET；全流程累计4次含之后3次辅助读取。原报告与脚本保留，不重复已成功产品写入来覆盖结果。定位/空名称注入/视口错误与中间失败均保留，不伪称全程首次通过。
- 收尾阶段没有重跑产品测试/构建/浏览器写入；提交前后15个产品文件与78份覆盖率报告哈希不变，先前42输入/78报告/250证据冻结审计通过。四批按确认计划限制显式路径，不纳入frontend/coverage/或临时资源；已完成提交的实际门禁执行密钥扫描及空白检查。没有暂存Python文件；ruff不在PATH，格式门禁按原规则跳过，未安装或绕过。
- 第二批首次git diff --cached --check因pre-review历史档案EOF空行失败，停止后正式取得“规范化文件末尾”许可。仅移除7个末尾LF字节，正文未变；原始字节仍保留在closeout备份，原/规范化SHA256和逐字比较在archive-normalization.json。未使用--no-verify或修改规则。
- 明确NOT RUN：后端全量/覆盖率、adapter stdio E2E、Bandit、独立前端typecheck，以及真实浏览器项目/鉴权ABA/卸载排列、跨目标旧数据覆盖的真实复现、实际Undo回放、跨浏览器/穷尽布局/全程console录制。既有19项依赖告警（12High/6Moderate/1Low）、编译/后端测试警告仍未修复。

### 未闭合事项与资源

- 既有跨目标编辑的旧列表/完整快照数据覆盖风险、内部取消反馈不匹配、非阻断测试见证薄弱和README提示概述仍保留，未自动修复或新建任务；UNIT-DEFERRED继续延期。
- 本次收尾授权只包含任务分支提交、归档和journal；main未合并、未推送、未部署。工作树/分支、外置依赖、新浏览器资料、临时数据库和进程不清理；只读检查不等于当前登录会话/进程健康的新验收。
- 浏览器证据：`/tmp/crf-codelist-browser-20261120-uRTRRm/evidence/browser-acceptance.md`；自动化/复审备份：`/tmp/crf-codelist-followups-premerge-6cKvAjvk/`；本次提交/归档备份及字节审计：`/tmp/crf-codelist-closeout-fVtlafH5/`。均保留，不读私有状态文件。


### Git Commits

| Hash | Message |
|------|---------|
| `95ca293` | fix(codelist): 修复快捷新增刷新与弹窗会话收尾 |
| `7076d2e` | docs(task): 记录字典跟进契约与验收证据 |

### Status

[OK] **Completed**

### Next Steps

- 主分支仍未合并；本地合并、推送、部署及资源清理均需分别授权。
- 跨目标编辑旧数据风险、非阻断反馈/测试缺口及UNIT-DEFERRED继续保留，未自动修复或新建任务。


## Session 41: 管理员正式留档与冻结渲染验收收尾
<!-- trellis-session: v=2 fp=4fd8d919061f9ab2 -->

**Date**: 2026-11-28
**Task**: 管理员正式留档与冻结渲染验收收尾
**Branch**: `task/crf-c2`

### Summary

完成 C2 设计快照、冻结双原件与管理员边界验证，保留 0.8.0 发布并仅归档 C2；收尾提交及 main 正常推送另有核验，不部署或清理资源。

### Main Changes

- 完整持久化设计快照、固定双原件和管理员只读留档工作台；产品交换排除私有历史。
- Windows 创建时 Job 绑定、受限管道与写入预算；独立静态复核与真实原生包证据分别归属。
- 经用户确认正常合并远端 0.8.0，仅归档 C2 并保留全部工作树、分支和证据。

### Git Commits

| Hash | Message |
|------|---------|
| `6a9be80` | feat(baseline): 新增管理员正式留档与冻结双原件 |
| `e7e0a3a` | docs(task): 记录 C2 契约实现与验证证据 |

### Testing

- [OK] 0.8.0 整合后 C2 后端354通过；前端1129项源码及1022项组件测试通过，lint零错误/2826警告，工作树构建通过。
- [OK] 此前后端全量2139通过、覆盖11694/12937且不下降；本轮未重跑全量覆盖、浏览器或原生包。

### Status

[OK] **Completed**

### Next Steps

- 仅按已确认范围完成日志提交、本地快进合并和 main 正常推送；最终远端 SHA 与收据保存在外部证据目录。
- 后续任务、部署、生产服务与资源清理均需另行明确授权，不自动启动。


## Session 42: C3 历史差异与修订说明验收收尾
<!-- trellis-session: v=2 fp=9a4198fd4e44b0e5 -->

**Date**: 2026-11-28
**Task**: C3 历史差异与修订说明验收收尾
**Branch**: `task/crf-c3`

### Summary

完成管理员同项目历史差异对比和独立 Word 修订说明，Fable 四项发现已修复复核；仅归档 C3 并记录验收证据，按单独授权准备本地合并 main，不推送、不部署或清理资源。

### Main Changes

- 只读比较覆盖新增、删除、属性、相对顺序、共享影响与能力差异；保守行键/OID 身份判定、不猜重命名，独立 Word 报告绑定所选方向、筛选及结果 hash，不改历史原件或普通编辑/Agent 契约。
- Fable 独立审查发现报告逐行整表展开、反向比较文案、移动项置信度及实体 NULL 排序四项引入缺陷；先有10个后端/1个组件 RED 回归，再作最小修复，限定独立复核确认4/4，无新增回归。
- 产品9e5ff63、规范与验收c59402d已分开提交；仅 C3 归档于 .trellis/tasks/archive/2026-11/11-15-baseline-diff-report/（82a4f0e），完成日期2026-11-28，父任务4/8。工作树/分支与外部证据保留，其他规划任务未启动。

### Git Commits

| Hash | Message |
|------|---------|
| `9e5ff63` | feat(history): 新增历史差异对比与独立修订说明 |
| `c59402d` | docs(task): 记录 C3 契约与审查验收证据 |

### Testing

- [OK，既有全量] 隔离后端 python -m pytest --cov=src --cov=main --cov-report=term-missing:skip-covered：2260 passed，覆盖12227/13478=90.718207%，高于2139例基线90.391899%；现有1656项警告保留。
- [OK，既有全量] frontend npm test：1140个node测试、57文件1076个组件测试通过；同配置覆盖lines92.23%、statements88.81%、functions90.35%、branches82.10%，四项均不下降且>=80%。
- [OK，既有检查] python -m ruff format --check .（231文件）、npm run lint、定向Prettier、npm run build和VITE_BASE_PATH=/crf/独立临时构建通过；未修改runner、依赖、发布流程或在用主树产物。
- [OK，实际隔离浏览器] 根路径桌面/390px及/crf/反向V2→V1比较、筛选清空、真实Word下载通过；实际文件方向、筛选、结果/文件hash一致，关键截图已查看，无console错误。仅任务进程已停止，临时文件保留，未读取真实凭据/数据库或访问systemd/8888。
- [OK，独立复核] Fable另跑79后端、54组件、11node及临时语义/增长探针；同结果17个DOCX包part逐字一致，cell计数4N+81。仍有python-docx/lxml grid查询增长；20k行合成纯渲染24.70s不是端到端线性或生产时限保证，预算与租约不放宽。
- [OK，本轮收尾] 15个源码/测试SHA256与上述全量检查点一致；归档7文件除status/completedAt外内容保留，curated implement/check各3条验证通过，正常提交门禁及脱敏Gitleaks预扫通过。超长spec自动注入警告保留，未改hook或阈值。本轮只改任务/日志，不重复跑代码测试、构建或浏览器。
- [BLOCKED] Bandit缺本地模块；完整DOCX XSD校验缺工具导出/defusedxml。未安装依赖或修补工具；已有ZIP/XML结构、内容、宽度和有界写入测试不能替代完整XSD。
- [NOT RUN] Word/WPS视觉、Windows/macOS C3原生验收、生产容量/真实部署、adapter stdio E2E及独立前端typecheck；在用8888服务未更新。所有修复前RED及验收脚本中间失败详见归档verification.md，不伪称首次全部通过。

### Status

[OK] **Completed**

### Next Steps

- 完成本日志独立中文提交后，仅执行已授权本地快进合并；核对main/task分支、归档及清洁状态。任何冲突或非本会话改动先调查，不强制覆盖。
- 不推送、不部署、不重建在用main前端、不重启systemd/8888，不删除task/crf-c3、工作树或/tmp证据；下一子任务C6仍需另行指示。


## Session 43: 中继接线带保留验收与本地交付
<!-- trellis-session: v=2 fp=0e46f570388a6eb4 -->

**Date**: 2026-12-06
**Task**: 中继接线带保留验收与本地交付
**Branch**: `docs/relay-autonomy-wiring`

### Summary

应用提示词与Trellis接线按A/B/C三组提交、合入main并归档；用户另行确认一并发布8个既有业务/历史提交，普通合并保留远端0.9.0后已正常推送。当前任务工作树与本地分支已非强制清理，其他工作树及恢复快照保留。六个安装文件由规则源会话完成同步，本会话只读核验内容一致；其旧备份回执路径现已缺失，单列为未解决警告。用户接受的流程停点瑕疵与历史比较未运行两项保留，以及原始FAIL/BLOCKED证据，均不改写为通过。

### Main Changes

- 3.3判断完成：无需新增项目规范，不新增API/DB/跨层契约、不扩大到业务代码、hooks、settings、依赖或发布。
- A七文件76e57f7、B四文件55f0a5c、C九文件8090ea2；本地main快进合并，当前任务归档提交f1545ce、原日志提交bbc7fe7。
- 用户选择“一并发布”后，普通合并ed2110e保留远端7df0c45的0.9.0及既有本地历史，git push origin main成功；直接查询远端SHA与本地一致，分叉计数0/0。
- 仅正常移除本任务工作树和本地分支；仓库外私有备份`~/.crf-editor-relay-delivery-20261206.LuPSRl/`保留20个忽略文件、21文件原始快照和两份原日志文件，散列复核通过，另10个工作树未动。本次补记沿用Session 43，不重复归档或新建会话。

### Git Commits

| Hash | Message |
|------|---------|
| `76e57f7` | docs(workflow): 接入原生中继与独立验证流程 |
| `55f0a5c` | docs(trellis): 对齐中继路由与操作授权边界 |
| `8090ea2` | chore(task): 记录接线验收与两项保留 |

### Testing

- [LIMITED] 既有NEW T和两路独立R按冻结状态完成；测试未发现阻断、契约主审原结论FAIL且R4-C1由用户接受为非必须修复保留、安全视角PASS，不伪称所有技术标准通过；模型身份/多样性未验证。
- [OK] 本次提交前文件清单、冻结源一致性、任务jsonl与空白检查通过；A/B/C及归档正常提交门禁gitleaks无泄漏。原始文档验证结果继续沿用，未重新运行独立代理。
- [PASS] 本轮只读收尾核对：归档task.json为completed；任务工作树路径、注册项及本地分支均已移除；20/20忽略文件与21/21原始快照散列一致，两份原日志仍在；六个安装文件均为普通单链接文件，SHA-256与维护源及此前读取的回执散列表6/6一致。本会话未覆盖安装文件，内容一致不等于模型行为已验证。
- [WARNING/NOT VERIFIED] 规则部署旧备份`~/.claude-rule-backup-20261206.dyvxaE/`及其deployment-receipt.md现均缺失；原先读取成功、后续FileNotFound的事实保留，原因未知，未删除或重建。应用恢复备份不替代旧规则备份；此项是新警告，不冒充用户已接受的第三项保留。
- [BLOCKED/NOT RUN] 历史八文件旧快照比较未重做。ruff不可用且本轮无Python源文件暂存；业务测试、覆盖率、构建、浏览器、模型默认路由/服从性/多样性评测均未运行。未运行生产部署、服务重启、打标签或发布流程。

### Status

[LIMITED] **Completed with user-accepted reservations** — 两项保留不变，另有旧规则备份回执缺失警告。

### Next Steps

- 保留仓库外应用恢复材料及现有快照；旧规则备份/回执缺失需单独调查，不臆测原因、不重建为“原始回执”，也不扩大清理范围。
- 本轮只独立提交并正常推送最终行政证据补记，最终HEAD/远端一致性记入私有交付回执；不追加第五轮修复，不改已验收的接线源文件。


## Session 44: C7 用户指定完成归档（保留验收未通过项）
<!-- trellis-session: v=2 fp=d59ac780042cabc4 -->

**Date**: 2026-12-15
**Task**: C7 用户指定完成归档（保留验收未通过项）
**Branch**: `task/system-full-backups`

### Summary

按用户明确要求“提交，然后收尾，记得标记为已完成”，本地提交 C7 产品与规范，将 C7 及其六个执行子任务标记 completed 并归档。这里的完成是用户要求的任务行政收尾，不表示质量验收通过：独立 T 验收仍为 FAIL；后端覆盖率下降、前端全套超时且覆盖率未生成、Bandit 缺失、最终两路审查未运行均保留。未执行新修复、依赖安装、合并、推送、部署或分支/工作树/测试证据清理。

### Main Changes

- 产品提交 efba6ab：64 个代码、测试、文档路径；规范提交 411770a：5 个 .trellis/spec 路径；正常提交门禁通过，未跳过钩子。
- C7 与六个执行子任务归档至 .trellis/tasks/archive/2026-12/，task.json 均由 archive 命令标记 completed；父任务、C5、C8 和其他任务不关闭。
- 任务元数据、relay-state 与本日志明确记录用户指定完成、质量验收 FAIL、未运行项和保留的外部临时证据，不将旧代理的失败或受阻交接改写为成功。

### Git Commits

| Hash | Message |
|------|---------|
| `efba6ab5f8be554e99d30b358478bf740baf2489` | feat(backup): 实现 C7 管理员系统全量备份与留档 |
| `411770a837b82df0063f51bcf9c5f3a0aca65bde` | docs(spec): 同步 C7 全量备份合同与安全边界 |

### Testing

- [OK] PASS（既有独立 T）：后端全套 pytest-cov 命令退出 0，4793 passed、32 skipped；原始日志 /tmp/c7-independent-T-3a88qbci/backend.log。
- [FAIL] 既有独立 T：总覆盖率 19629/21358=91.904673% < 基线 15718/16913=92.934429%；src 19444/21139=91.981645% < 基线 15535/16696=93.046239%；不因高于 80% 而放行。
- [FAIL] 既有独立 T：npm test 退出 1，node:test 1284 通过，Vitest 1680 通过、1 超时；Vitest coverage 命令也因 DeferredResponseIdentityT5.spec.js:61 的 5000ms 超时退出 1，未生成当前前端覆盖率报告。
- [OK] PASS（仅隔离诊断）：npm run test:component -- tests/component/DeferredResponseIdentityT5.spec.js 退出 0，1 项通过、2.95s；未改代码或超时，不能替代整套失败或证明根因。
- [OK] PASS（既有独立 T）：npm run lint 退出 0，0 errors、3184 warnings（基线 3185）；npm run build 的临时目录构建退出 0。
- [BLOCKED / NOT RUN] Bandit 未安装，未进行安装；最终主审和第二只读审查均未运行。C5 真实浏览器、原生 Word/WPS/macOS、断电/生产规模、真实备份恢复均未运行。
- [OK] PASS（本轮提交前）：70 份冻结输入散列一致，64 产品与 5 规范路径核对无越界；gitleaks 无泄漏、语法、Ruff 格式和空白门禁通过。收尾只改任务/日志，不重跑业务测试或修改验收口径。

### Status

[LIMITED] **已按用户要求完成任务收尾；质量验收仍为 FAIL。**

### Next Steps

- 保留 /tmp/c7-independent-T-3a88qbci、/tmp/c7-closeout-ktRqs1 和历史恢复证据；任何清理需要另行授权。
- 本任务按用户要求结束；后续若要解除验收缺口，需另行批准有效补测和前端整套超时诊断，不自动增加第 13 轮；Bandit 安装需单独授权。
- 仅完成本地提交；不合并到 main、不推送、不部署、不操作 systemd/8888、不删除分支或工作树。


## Session 45: C7遗留修复收尾与C8依赖交接
<!-- trellis-session: v=2 fp=1a9f56af9a34c1e8 -->

**Date**: 2026-12-16
**Task**: C7遗留修复收尾与C8依赖交接
**Branch**: `task/c7-followups`

### Summary

按用户决定接受当前C7状态并本地提交合并收尾；保留旧比较响应和后端覆盖率下降，技术验收不改写为通过。

### Main Changes

- 修补清单读取、状态、ZIP64、残留统计及管理员行操作反馈；产品与合同独立提交。
- 归档12-16-c7-followups，父任务指向c8-handoff.md；不启动C8、不推送或部署、不删除工作树和临时目录。

### Git Commits

| Hash | Message |
|------|---------|
| `6d733ba` | fix(backup): 修补C7备份边界并补齐交接回归 |
| `666be7f` | docs(spec): 同步C7故障反馈与C8交接边界 |
| `991e9ea` | docs(spec): 明示C8交接保留的比较生命周期缺口 |

### Testing

- [PASS TESTS / FAIL NONDECREASE] 后端4938通过/32跳过；覆盖率93.428478%与源码93.520875%，高于80%及原始基线但低于紧邻修复前基线。
- [PASS / NOT RUN NATIVE PICKER] 前端1284项Node与1750项组件通过，四项覆盖率达标，lint/build及Python规范通过；隔离浏览器13项通过，原生文件选择器未验证。
- [SCAN WITH FINDINGS / FAIL REPRO / NOT RUN FINAL CHECKS] Bandit完成但78条中低提示未清零；延迟旧比较响应跨集合复现失败；额度用尽后未做新独立复测和两轮最终审查。

### Status

**Administratively completed with user-accepted known limits; technical acceptance BLOCKED.** Local merge authorized and pending at journal creation; no push/deployment/resource removal.

### Next Steps

- C8会话从归档交接及合并后的main核对备份集/外部控制协议，沿用其自身计划与实施授权；不得把C7比较回调作为恢复确认凭据。


## Session 46: C8 管理员整系统回档、保护轮换与验收收尾
<!-- trellis-session: v=2 fp=ac2d2b3b70ed80be -->

**Date**: 2026-12-28
**Task**: C8 管理员整系统回档、保护轮换与验收收尾
**Branch**: `task/system-backup-recovery-exec`

### Summary

完成系统回档、故障退回、四份保护轮换及路径和版本检查。第六轮后端 7881 通过、32 跳过，覆盖率 94.13%；前端 2005 + 1290 通过，覆盖率首次超时后原样两次通过。第五轮隔离浏览器 11 组通过。提交前模拟值等价改写复验 8 项，合入远端 0.11.0 后复验 111 项。未部署，真实断电、跨盘和大规模验收仍待安排。

### Git Commits

| Hash | Message |
|------|---------|
| `190c762` | feat(recovery): 实现管理员整系统回档、故障退回与保护轮换 |
| `ae24d06` | docs(spec): 固化系统回档和备份安全边界及上线限制 |
| `ad3851d` | docs(task): 记录C8执行过程、验收结果与上线限制 |

### Status

[OK] **Completed**


## Session 47: 代码精简、Word 导出提速与 WSL2 浏览器验收
<!-- trellis-session: v=2 fp=2d04ab5c4c0a0bd4 -->

**Date**: 2026-12-28
**Task**: 代码精简、Word 导出提速与 WSL2 浏览器验收
**Branch**: `main`

### Summary

合并后后端 7955 通过、32 跳过，覆盖率 94.398%；前端 3325 通过。eCRF / aCRF 耗时减少 77.94% / 75.17%，各 181 个部件一致。隔离 Linux 浏览器通过，用户报告 WSL2 8888 实际部署验收通过。父任务及五个子任务已归档，历史残留另行延期。确认远端 main 为 f603df9，已清理本轮两个工作树和已合并分支。

### Git Commits

| Hash | Message |
|------|---------|
| `dfde073` | perf(editor): 提速 Word 导出和静态资源加载并精简前后端代码 |

### Status

[OK] **Completed**


## Session 48: Word 导出表单标题原生自动编号与兼容性验收
<!-- trellis-session: v=2 fp=c623b8cdf2aa3811 -->

**Date**: 2026-12-28
**Task**: Word 导出表单标题原生自动编号与兼容性验收
**Branch**: `main`

### Summary

按 agy 计划由 Sonnet 将表单标题自动编号移植至现行导出链路，保留提速优化、目录页码、标注和历史文档识别。本地合并并推送 main。后端 7970 通过、32 项可选测量跳过，覆盖率 94.4101%；前端 1287 项源码测试、2038 项组件测试和构建通过。LibreOffice 验证增删与重排，未做桌面 Word 交互验收。

### Git Commits

| Hash | Message |
|------|---------|
| `f2c64ac` | fix(export): 使用 Word 原生编号自动重排表单标题并兼容旧版导出 |

### Status

[OK] **Completed**


## Session 49: 清理旧平台残留并归档迁移任务
<!-- trellis-session: v=2 fp=a9b91804a2775fa6 -->

**Date**: 2026-12-29
**Task**: 清理旧平台残留并归档迁移任务
**Branch**: `main`

### Summary

按用户确认删除 22 个已跟踪旧平台残留文件（.agents/ 12 个、.gemini/ 8 个、.claude/agents/trellis-check.md、.claude/skills/trellis-before-dev/SKILL.md），并将 12-14-migrate-to-0.6.18-lean.1 标记 completed 归档到 archive/2026-12/；改动尚未提交。

### Git Commits

(No commits - planning session)

### Status

[OK] **Completed**


## Session 50: 删除项目规则中外部 CLI 不得常规审核的限制
<!-- trellis-session: v=2 fp=e9cf480c37bd54b4 -->

**Date**: 2026-12-29
**Task**: 删除项目规则中外部 CLI 不得常规审核的限制
**Branch**: `main`

### Summary

按用户要求删除项目规则中默认禁止外部 CLI 参与常规审核的条款：更新 .claude/CLAUDE.md、.context/prefs/workflow.md 与 .trellis/spec/guides/git-and-tooling-conventions.md §5，允许外部 CLI（如 agy）作为只读委托审查代理参与常规审核；未改动代码，未运行代码测试。

### Git Commits

| Hash | Message |
|------|---------|
| `e2b4fd3` | docs(workflow): 删除项目规则中外部 CLI 不得常规审核的限制 |
| `85ca3e4` | docs(trellis): 允许外部 CLI 作为只读审查代理参与常规审核 |

### Status

[OK] **Completed**


## Session 51: C5 专项修复收尾：B8 空表单、B11 容量预览、B4 比较归属
<!-- trellis-session: v=2 fp=eccfa957e66c4b90 -->

**Date**: 2026-12-29
**Task**: C5 专项修复收尾：B8 空表单、B11 容量预览、B4 比较归属
**Branch**: `fix/b4-comparison`

### Summary

三项修复分别验收并归档。保留原始失败、专项复测边界与历史限制；B13 按用户要求跳过，不视为通过。C5 与父任务未关闭。

### Main Changes

- B8 预览补齐与 Word 一致的一行两列空表格；B11 预计保留量计入未选中清理的定时组。
- B4 完整备份比较与报告绑定集合、项目和有序记录；旧请求不得回写或解锁新请求。

### Git Commits

| Hash | Message |
|------|---------|
| `30cf743` | fix(preview): 为空表单补齐与 Word 一致的一行两列预览 |
| `d88cb3a` | docs(trellis): 记录空表单预览修复及严格比对证据 |
| `90adb1e` | docs(trellis): 记录 C5 浏览器验收、空表单复测和父任务交付矩阵 |
| `b6f08f8` | fix(backup): 预览保留容量计入未选中清理的定时备份 |
| `9764133` | docs(trellis): 记录完整备份保留容量修复与浏览器对照验证 |
| `39bb482` | docs(trellis): 回填 C5 补验与完整备份容量修复证据 |
| `8913456` | fix(backup): 切换集合、项目或记录时丢弃过期比较和修订摘要 |
| `00e3178` | docs(trellis): 记录 B4 比较修复、双向浏览器验收与 B13 跳过范围 |

### Testing

- [OK] B8 组件级 Chrome 严格比对 5/5 行、10/10 格；B11 备份与恢复绑定 704 项通过、两个预览入口完成真实浏览器对照。
- [OK] B4 前端 1287 Node、2060 组件，覆盖率四项不下降；3 项后端权限与报告测试通过。Chrome 复现旧版失败，修复后正反向 Word 摘要与跨选择验证通过。

### Status

[OK] **Completed**

### Next Steps

- C5 和父任务继续以交付矩阵为准；不把 B13、未实测的清理执行或其他遗留限制记为已通过。


## Session 52: C6 H3–H5：大历史项目删除保护与恢复优先
<!-- trellis-session: v=2 fp=4b6c3a7dd7ded446 -->

**Date**: 2026-12-29
**Task**: C6 H3–H5：大历史项目删除保护与恢复优先
**Branch**: `main`

### Summary

复核交付矩阵 L87–L90。彻底删除限制 256 MiB/5,000 条并提供分批预清理；恢复最多等待 10 秒且优先于后台采集，等待期查询不误报未提交；导出跳过统计表；补齐 C6 证据测试。后端 8,080 通过、94.46%；前端 1,287+2,108 通过；隔离浏览器 1440/390 px 通过。未部署；真实 systemd、Windows/UNC、断电、生产规模未验证。

### Git Commits

| Hash | Message |
|------|---------|
| `f970f22` | feat(history): 限制大历史项目彻底删除并让恢复优先于后台采集 |
| `fad89f2` | docs(trellis): 记录 C6 H3–H5 实现、验收与交付矩阵复核 |

### Status

[OK] **Completed**
