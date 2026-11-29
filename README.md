# CRF 编辑器

[English](./README.en.md) | **中文**

## 项目介绍

CRF（Case Report Form，病例报告表）编辑器是一个用于临床研究的表单设计和管理工具。系统支持创建、编辑和管理临床研究项目中的各类表单，并能将表单导出为标准的 Word 文档格式。

### 主要功能

- **项目与权限管理**：创建和管理临床研究项目，支持账号密码登录、管理员用户管理、项目隔离与管理员独立工作台
- **访视管理**：定义和管理研究访视流程，支持访视序列和表单关联；「访视流程」工作区以页面内矩阵 / 单访视双视图维护访视与表单的关联关系
- **表单设计**：可视化全屏表单设计器，支持多种字段类型（文本、数值、日期、单选、多选、复选等）、字段拖拽排序（提示线即插入边界，字段落到目标行上方；列表末尾提供「拖到此处移至末尾」落点），并可为表单添加设计备注；日期时间 / 时间字段支持仅到小时的格式（日期时间 `yyyy-MM-dd HH`，时间 `HH` / `hh AP`）
- **实时预览与快编**：数值字段的小数位数未设置时，预览和 Word 导出均按 0 位小数显示，不改写存量数据，显式设置的小数位数保持不变；设计器底部提供实时预览，支持双击预览字段快速编辑标签、颜色、横向显示与默认值等实例属性；字段行复制先生成本地草稿，点击「保存」后才入库，日志行复制因不属于字段库仍直接保存；完全模式下设计器与访视表单预览都可在 eCRF / aCRF 视图间切换，纸面标题旁显示表单 OID（无 OID 不显示），aCRF 字段 OID / 表单 domain 标注支持竖直拖动、位置持久化（底色 75% 半透明），并与导出样式统一
- **字段库 / 代码列表 / 单位管理**：统一管理字段定义、选项字典和测量单位，支持复用与标准化；字段库中单选 / 多选字段可直接内联新增或编辑所引用的选项字典内容，无需切换到字典页；内联新增 / 编辑确认时若标签框仍有未点击「添加」的内容，会先弹「未添加选项」提醒，可选择「添加并保存」或「返回编辑」（字段库与设计器共用）；内联编辑的「影响提醒」只在字典被两个及以上表单引用时弹出，同一表单内的多处引用直接保存；复选字段为不关联字典的单一复选框，可设置复选文本（为空时默认为 ✔），预览和 Word 导出显示为「字段标签 | □复选文本」
- **列表排序与序号快编**：字典、选项、单位、字段、访视、访视内表单，以及表单设计器左侧表单列表均支持拖拽排序；双击「序号」可直接输入目标位置并复用既有 reorder 接口快速移动
- **被引用删除保护**：字典、单位、字段、表单被引用时，单个删除会弹窗列出引用位置并拒绝删除（需先解除引用；仅被字段库中未放入表单的字段引用的字典/单位同样拦截）；批量删除在同一个弹窗中分组展示——被引用的对象仅提醒不可删除，未被引用的确认后删除，混合情况提示「已删除 N 个，M 个未删除」
- **基础 / 完全编辑模式**：默认隐藏 OID / 变量名等高级标识符，完全模式下统一显示并可维护；表单 / 字段 / 字典 OID 编辑时限制为仅字母、数字、`-`、`_`、`.`，非法字符即时拦截且不改写存量；新建或人工改写的表单 / 字段 / 字典 / 单位 / 访视 OID 在录入与保存时自动转为大写（仅转换 ASCII 字母，非 ASCII 不膨胀改写；历史值、导入值与快照恢复保持原样，单位 / 访视 OID 不新增字符集限制；字段复制生成大写 `_COPY` 后缀 OID，人类可读名称不变；OID 仍区分大小写，存量小写 OID（如 `ae01`）与新录入的 `AE01` 是不同标识、不会自动合并，设计器中如需沿用存量字段定义请从候选列表选择）；字典选项编码与标签一样不限制字符内容；项目数据库类型为「赛美斯」时，人工修改保存的字段 OID 不超过 8 位、表单 OID 不超过 10 位（系统自动生成值与未改动的存量值不受影响），且录入时字段/表单 OID 输入框即按 8/10 位阻断键入与粘贴（其他项目不限制）
- **导入能力**：支持模板库 `.db` 导入、项目数据库导入 / 整库合并导入，以及 Word `.docx` 导入对比预览与原文截图证据面板（确定性解析，「导入效果」预览逐字段渲染解析结果）；未完成导入的 Word 文档以及进程中断后遗留的项目数据库导入临时文件，默认 24 小时后自动清理；模板库导入成功后，工作区会立即展示本次导入的第一个新表单（取消切换则保留原表单与未保存草稿）
- **模板字段查询**：完全编辑模式下可打开只读、非模态可拖拽的「模板字段查询」弹窗，检索模板库全量可用字段实现 OID / 标签 / 来源表单 OID 互查（自动排除标签字段、日志行与软删项目）；搜索按「字段精确/包含 > 表单 OID 精确/包含 > 字段模糊 > 表单 OID 模糊」四组排序并复用全局模糊规则，来源列内联多行展示「表单OID 表单名称」（无 OID 仅示名称、仅字段库示「仅字段库」）；来源只读，其余有值的单元格点击即可复制
- **导出能力**：支持 Word 导出（eCRF / aCRF）与数据库导出；Word 导出内置短时频率限制，填写线会按列宽自适应，目录可预渲染并在可用 LibreOffice 时写入真实页码；aCRF 会在不扰动 eCRF 表格文本的前提下叠加浮动 OID / domain 注释框（底色 75% 半透明，避免整块遮挡原文，文字与边框保持不透明），预览与导出共享标注几何与红色系样式，同时提供预览 / 导出严格表格字段一致性校验脚本
- **项目复制与 Logo**：支持项目深拷贝与运行时 Logo 上传、复制、删除联动处理
- **访视表单预览**：在访视管理面板中直接预览各表单的字段内容布局，复用 Word 预览行高拖拽体验，并在 aCRF 视图下显示与导出一致的可持久化标注；访视预览与设计器预览统一为固定 A4 页面，aCRF 红色标注框默认与单元格纵向居中对齐
- **会话管理**：顶栏显示 JWT 会话剩余时间，临近过期提醒，并支持点击续期
- **设置与数据**：普通用户设置按「账号 / 界面 / 项目与数据」三张卡片分组，账号行提供修改密码与退出登录；编辑模式用「基础 / 完全」、主题用「浅色 / 深色」分段选择并即时保存偏好；当前项目与 Agent 授权、导出（当前项目 / 所有项目）、导入（项目文件 / Word 文档）集中展示，无项目时相关操作禁用；管理员保留全局配置及「关闭 / 保存」。设置弹窗支持深色主题、窄屏换行及小窗口内滚动
- **全局模糊搜索与暗色模式**：项目、访视、表单、字段、代码列表五个标签页均内置搜索框，搜索结果优先展示完全匹配项，部分匹配按命中文本长度从短到长排列，并支持亮色 / 暗色主题切换
- **桌面发行**：支持 PyInstaller 打包、本地浏览器自动打开与系统托盘运行

## 技术架构

### 技术栈

**后端**

- **框架**：FastAPI + Uvicorn
- **数据库**：SQLAlchemy ORM + SQLite
- **数据校验**：Pydantic v2
- **配置管理**：PyYAML
- **文档导出**：python-docx
- **测试框架**：pytest + hypothesis

**前端**

- **框架**：Vue 3 + Vite
- **组件库**：Element Plus
- **拖拽排序**：vuedraggable + sortablejs
- **测试框架**：node:test + 轻量属性测试工具（testProperty.js）；vitest + @vue/test-utils + happy-dom 组件挂载测试（`tests/component/`）
- **可选运行时**：LibreOffice（Linux/macOS 下 Word 导入原文截图必需；同时用于服务器侧预计算 Word 目录页码——缺失时截图面板不可用，目录保留非空回退页码并由 Word 域后续校正）

### 项目结构

```text
CRF-Editor/
├── config.yaml.example      # 配置示例（含全部可选参数），复制为 config.yaml 使用
├── backend/
│   ├── main.py              # FastAPI 应用入口
│   ├── app_launcher.py      # PyInstaller 桌面入口
│   ├── requirements.txt     # Python 运行依赖
│   ├── requirements-dev.txt # Python 开发 / 测试依赖
│   ├── src/
│   │   ├── models/          # 数据模型层（SQLAlchemy ORM）
│   │   ├── repositories/    # 数据访问层
│   │   ├── services/        # 业务逻辑层（导入 / 导出 / 排序 / 克隆等）
│   │   ├── routers/         # API 路由层（认证、项目、访视、表单、字段等）
│   │   ├── schemas/         # 请求/响应数据结构（Pydantic）
│   │   ├── config.py        # 配置加载与原子更新
│   │   └── database.py      # SQLite 引擎、Session 与轻量迁移
│   └── tests/               # pytest / hypothesis 测试
├── frontend/
│   ├── src/
│   │   ├── components/      # Vue 组件
│   │   ├── composables/     # Vue composables
│   │   ├── styles/          # 全局样式
│   │   └── App.vue          # 根组件
│   ├── tests/               # node:test 回归测试 + tests/component/ vitest 挂载测试
│   ├── package.json         # 前端依赖与脚本
│   ├── vite.config.js       # Vite 配置
│   └── README.md            # 前端模块说明
└── assets/
    └── logos/
        └── README.md        # 静态 Logo 资源说明
```

### AI 协作上下文

- 根级上下文：`.claude/CLAUDE.md`
- 后端模块上下文：`backend/.claude/CLAUDE.md`
- 前端模块上下文：`frontend/.claude/CLAUDE.md`
- 结构化索引：`.claude/index.json`

这些文档面向 AI 辅助开发，记录模块边界、入口、跨栈契约、测试策略与安全部署约束；功能、命令或测试入口变更时应同步更新。

## 安装教程

### 环境要求

- Python 3.10 或更高版本
- Node.js：仅构建前端需 `^20.19.0 || >=22.12.0`（Vite 7 要求）；完整前端开发（含 vitest 5 组件挂载测试）需 `^22.12.0 || ^24.0.0 || >=26.0.0`
- LibreOffice（Linux/macOS 下 Word 导入原文截图证据面板必需，Ubuntu/Debian 可执行 `sudo apt install libreoffice-writer-nogui`；同时用于服务器侧预计算 Word 目录真实页码——缺失时截图面板不可用，目录保留非空回退页码并由 Word/WPS 更新域校正）
- Windows + MS Word（可选，Word 导入原文截图证据面板的 Windows 渲染后端，需另装 `pywin32` 与 `docx2pdf`；也可改用 LibreOffice）

### 安装步骤

1. 克隆仓库

```bash
git clone https://github.com/your-username/CRF-Editor.git
cd CRF-Editor
```

2. 创建虚拟环境

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate
```

3. 安装后端依赖

```bash
pip install -r backend/requirements.txt
```

4. 安装前端依赖

```bash
cd frontend
npm install
```

5. （可选）自定义配置

复制根目录下的 `config.yaml.example` 为 `config.yaml` 后按需修改（该示例包含全部可选参数及默认值说明）：

```bash
cp config.yaml.example config.yaml
```

完整可选参数如下（未填写字段使用注释标注的默认值，相对路径以项目根目录为基准解析）：

```yaml
app:
  title: CRF编辑器                     # 应用标题，默认 CRF编辑器
database:
  path: ./database/crf_editor.db       # SQLite 文件路径，默认 ./crf_editor.db
storage:
  upload_path: ./uploads               # 上传目录，默认 ./uploads
server:
  host: 0.0.0.0                        # 监听地址，默认 0.0.0.0
  port: 8888                           # 监听端口，默认 8888
template:
  template_path: ./database/xxx.db     # 模板库 .db 路径，须在白名单目录内且后缀 .db，默认空
admin:
  username: admin                      # 保留管理员用户名，默认 admin
  bootstrap_password: change-this-before-production  # 保留管理员初始密码，默认空
auth:
  secret_key: change-this-dev-only-secret  # JWT 密钥，仅开发用；生产须用 CRF_AUTH_SECRET_KEY
  algorithm: HS256                     # JWT 算法，默认 HS256
  access_token_expire_minutes: 60      # 令牌有效期（分钟），1-60，默认 30
recycle_bin:
  interval_minutes: 60                 # 巡检间隔（分钟），1-1440，默认 60
  min_retain_hours: 24                 # 容量清理的最短保留时间（小时），0 关闭保护，默认 24
  age:
    enabled: false                     # 是否启用按删除时间清理，默认 false
    value: 30                          # 阈值，>=1，默认 30
    unit: day                          # day / month / year；month=30天，year=365天
  size:
    enabled: false                     # 是否启用按回收站总估算大小清理，默认 false
    value: 500                         # 阈值，>=1，默认 500
    unit: MB                           # MB / GB；大小为估算值，不等于数据库文件实际增量
```

公网部署建议优先使用根目录 `.env.example` 中列出的 `CRF_*` 环境变量，尤其是：

- `CRF_ENV=production`
- `CRF_AUTH_SECRET_KEY=<随机长密钥>`
- `CRF_AUTH_ACCESS_TOKEN_EXPIRE_MINUTES=60`
- `CRF_ADMIN_BOOTSTRAP_PASSWORD=<生产环境保留管理员初始密码>`

生产模式下有以下默认安全收敛：

- 必须通过 `CRF_AUTH_SECRET_KEY` 提供密钥，`config.yaml` 中的 secret 不再作为生产兜底
- `/docs`、`/redoc`、`/openapi.json` 默认关闭
- 响应统一附带基础安全头
- 登录与高成本导入接口启用单机内存限流
- 项目 Logo 禁止 SVG/XML，历史危险 Logo 读取也会被拒绝
- `template_path` 必须位于白名单目录内，且文件后缀必须为 `.db`

### 回收站自动清理

管理员工作台的「项目回收站」支持配置自动清理策略（默认关闭，配置写入根目录 `config.yaml` 的 `recycle_bin` 段）：

- **年龄规则**：删除 `deleted_at` 超过 N 天/月/年的回收站项目（`month=30 天`，`year=365 天`，不做日历月 / 闰年换算）
- **容量规则**：当回收站内所有项目的**估算总大小**超过 N MB/GB 时，从最早删除的项目开始逐个彻底删除，直到总量回落到阈值以内
- **最短保留时间**：容量规则可额外配置「最短保留时间（小时）」保护刚删除的项目；`0` 表示关闭该保护
- **预览将删除**：保存前可先试运行预览命中的项目列表

注意：

- 「大小」是按项目结构和 Logo 文件估算的近似值，**不等于** SQLite 数据库文件的实际磁盘增量
- 自动清理会执行**不可恢复**的彻底删除，请先使用预览与二次确认
- 清理循环为**进程内单实例任务**；与登录/导入限流器类似，不适用于多实例共同写同一数据库的部署方式

## 使用说明

### 启动服务

**方式一：生产模式**（先构建前端，再启动后端）

```bash
# 1. 构建前端
cd frontend
npm run build

# 2. 启动后端（后端托管前端静态文件）
cd ../backend
python main.py
```

服务启动后访问 `http://localhost:8888` 打开 Web 界面。

> 若要把前端部署到子路径（如 `/crf/`，与其它站点共享域名），需改用子路径 base 构建：`cd frontend && VITE_BASE_PATH=/crf/ npm run build`，并在 Nginx 反代层把 `/crf/` 前缀剥掉后转发给后端。默认构建产物只走根路径 `/assets/...`，桌面版打包必须使用默认构建（见「方式三」警告）。

设置 `CRF_ENV=production` 时，uvicorn 自动关闭热重载（适合长期运行）；需要「后台运行 + 开机自启」时请使用下面的「生产部署（Linux / systemd）」章节。

如果设置了 `CRF_ENV=production`：

- 访问 `/docs`、`/redoc`、`/openapi.json` 会返回 404
- 登录接口固定为 `POST /api/auth/login`
- 若不存在可用保留管理员，启动阶段会使用 `CRF_ADMIN_BOOTSTRAP_PASSWORD` 初始化或修复管理员账号；缺失时启动直接失败
- 登录接口与数据库 / Word 导入接口会返回统一 429 JSON：`{"detail":"操作过于频繁，请稍后重试"}`，并附带 `Retry-After`

**方式二：开发模式**（前后端分别启动，热更新）

```bash
# 终端 1：启动后端
cd backend
python main.py

# 终端 2：启动前端开发服务器
cd frontend
npm run dev
```

前端开发服务器启动后访问 `http://localhost:5173`，API 请求自动代理到后端 `http://127.0.0.1:8888`。

开发模式下 API 文档见 `http://localhost:8888/docs`；生产模式默认关闭。

**方式三：桌面打包入口**（适用于 PyInstaller 发行包）

```bash
cd backend
python app_launcher.py
```

桌面入口会在本地启动后端服务、自动打开浏览器，并保持系统托盘图标运行。

> ⚠️ 打包前必须使用**默认根路径**构建前端（即 `cd frontend && npm run build`，不带 `VITE_BASE_PATH`）。桌面版通过 `http://127.0.0.1:8888/` 直接访问后端托管的静态文件，若误用子路径产物，页面会因请求 `/crf/assets/...` 而白屏。

### 登录与管理员迁移说明

- 登录统一使用现有 `username` + 密码，请求入口为 `POST /api/auth/login`。
- 旧历史账号若尚未设置密码，development 下会收到迁移提示；production 下统一返回通用未授权。
- 管理员登录后默认进入独立的用户管理工作台，不显示普通项目列表、设计器与 CRF 编辑入口。
- 管理员工作台顶部提供「用户管理 / 机构管理」双入口：用户管理保留用户、批量项目操作、回收站与清理策略；机构管理以全宽表格 + 弹窗编辑维护机构预设，上传 Logo 后列表立即显示缩略图，点击可放大预览；两页共享宽壳并通过 KeepAlive 无感切换（不重复拉取数据与 Logo）。
- 管理员可在用户管理工作台中为新用户设置初始密码，并为旧账号执行密码重置迁移。

### 基本操作流程

1. **管理员初始化（首次 production 启动）**：确认 `CRF_ADMIN_BOOTSTRAP_PASSWORD` 已配置，并在上线后立即审计保留管理员账号
2. **创建项目**：普通用户在项目管理界面创建新的临床研究项目
3. **定义访视**：添加研究访视节点，设置访视序列
4. **设计表单**：使用表单设计器创建 CRF 表单并维护设计备注
5. **添加字段**：从字段库选择或创建新字段；复制已有普通字段时先在设计器中生成草稿，确认内容后点击「保存」入库，配置字段属性与实例显示样式
6. **关联表单**：将表单关联到相应的访视节点，并在访视页以 eCRF / aCRF 视图预览布局与标注
7. **导入数据**：按需要执行模板库导入、项目数据库导入或 Word 导入对比预览
8. **导出结果**：将项目导出为 Word 文档或数据库模板

### 表单域（domain）

- 在「完全」编辑模式下，新建表单、编辑表单弹窗及设计器右侧「表单属性」均可填写可选的「表单域」。它是一个自由文本值，例如 `dM / Vs` 原样保存，不转大写、不拆分成多个域，也不进行标准库查询或 OID 校验。
- 域与名称、OID、纸张方向一起显式保存；取消不写入，保存失败保留输入。内联域修改会触发现有的保存／放弃／留在当前页提示。切换为基础模式只隐藏输入，不丢弃尚未保存的修改。
- 用户清空或改为全空白后保存为 `null`；非空内容保留大小写和空格，只修改其他属性时不改写已有域（包括旧数据的空值与空格）。保存后，设计器、访视 aCRF 预览及 aCRF Word 使用同一已存文本；显示时去除首尾空白，空域不显示标注，普通 eCRF 不变。

### 多页面编辑冲突保护

- 表单及字段的新增、保存、排序、删除、草稿保存和撤销／重做使用加载时的项目设计状态，避免旧页面静默覆盖已保存的修改。设计备注、aCRF 标注拖动和访视预览的标注保存同样受保护；这不是锁定项目，也不是多人实时协作。
- 发生冲突时保留本地输入和操作，先查看原内容、本地修改、最新内容及当前引用影响。取消不写入；确认只覆盖刚刚审阅的状态，期间再次变化会重新提示。目标已不在最新状态中时拒绝写入，不会静默重建或转向另一个字段。成功覆盖的撤销以实际被覆盖的内容为准，失败不增加历史。
- 设计被其他页面或 Agent 修改后，本页旧的撤销／重做不再执行：提示只用于查看最新内容，需点击「重新载入设计」，完整载入成功后才清空本表单的撤销记录。**已知限制**：本次未新增持久对象身份，同一项目内被删除后又以相同编号、OID 和绑定重建的对象无法与原对象区分，普通保存依靠审阅中展示的最新内容由用户确认；项目被删除重建后，旧页面的写入一律拒绝。
- 同一页面自己先后完成的保存、拖动、排序和撤销不会把自己上一次的保存当成冲突（例如先保存设计备注，再拖动字段或修改表单属性）；拖动或排序在冲突审阅中确认覆盖后，页面会重新载入最新设计。本页快捷新增字典／单位或整表复制后，只有服务器提供完整的写入前后状态标签（用于识别同一次设计状态的不透明标记），且读取到的内容能证明与本页连续写入一致时，下一次受保护保存才会直接继续；外部改动、旧服务器缺少标签或无法证明连续性时仍保守审阅，不会拿新标签配旧输入，也不会重复提交已成功的新增／复制。
- 在同一项目仍打开且登录状态未变化时，整表复制完成后会重新读取表单列表；即使复制期间切换所选表单，副本仍可显示并反馈结果，但不会切回源表单、重载当前字段、覆盖未保存输入／草稿或清空当前撤销记录。是否采纳原表单的连续写入证明仍受原选择约束，不会因刷新列表而让旧输入跳过冲突保护。正常响应返回副本编号后，只有当前列表确实包含该副本才提示「复制成功」；若较新的本页操作使旧列表读取失效且当前列表尚无副本，会提示「表单已复制，但当前列表尚未显示新表单，请刷新后核对，勿重复提交」。读取本身失败则提示「表单已复制，但列表刷新失败，请刷新后核对，勿重复提交」。离开项目后再返回、登录改变或关闭设计器，会丢弃旧复制的迟到列表／完成提示；无论何种情况都不自动重复复制，请先保留输入再核对结果。
- 设计器内「重新载入」成功后，会同时更新整张表单列表及其状态标签，保留当前所选表单，并移除已被外部删除的行；再编辑其他表单时使用重新读取的名称／域，不会把旧行配上新标签。重新载入仍经过原有未保存内容确认，只有完整读取成功、输入未变化且结果未被较新本页状态超越，才应用新内容并清空本表单旧撤销／重做记录。等待读取期间若修改表单／字段输入、切换字段编辑对象或新建草稿，会提示「重新载入未应用：读取期间编辑内容已变化，当前输入和撤销记录已保留」；即使先放弃旧字段编辑再输入新内容，也会保留且仍可保存。若输入未变，但期间已有本页新提交、更新的快照，或落地时排序／字段保存／草稿保存／成员变更／撤销回放仍在进行，本次读取也不会覆盖当前显示，会提示「重新载入未应用：读取期间本页有新操作或仍在进行的操作，当前显示和撤销记录已保留」。项目、选择或登录上下文已离开时静默取消。拒绝重载不会取消在途写入或清空历史；之后保存仍按原加载状态校验，外部变更仍需独立冲突审阅，取消保留本地输入。这不是全局编辑锁或所有并发刷新绝对最新的保证。
- 设计备注经过冲突审阅并保存成功后，只同步没有未保存修改的属性面板；已有草稿或脏输入（尚未保存的修改）及其原加载状态保持不变，随后保存仍需独立审阅。同步期间若已完成更新的重新载入，迟到的旧备注读取不会把内容改回去。快捷字典弹窗关闭或重开后，原操作的迟到读取也不会覆盖新选择、新草稿或新的弹窗会话。
- 在字段库或设计器快捷新增字典后，返回已经打开过的「选项」页会局部重读字典列表，保留仍存在的当前选择，不额外广播刷新其他编辑器。若字典已创建但后续读取失败，当次操作仍有效时会关闭原新增弹窗，并明确提示「字典已创建，但列表刷新失败，请刷新后核对，勿重复新增。」；读取成功却未找到新字典时，单独提示「已创建但当前列表尚未显示」，不会回绑未确认的数据。真正的创建请求失败仍保留原弹窗与输入供修正；已成功的创建不会自动重试。
- 若先在字段未保存提示中选择「取消」以明确放弃旧修改，再在重新载入确认中选择「保留当前内容」，编辑器会恢复当前页面已显示的持久字段及其原加载状态，不再显示已放弃的文字或使后续输入无法保存。这个取消步骤本身不重新读取设计、不写入，也不清空撤销；之后新输入可正常保存，有外部变更时仍需单独冲突审阅。若选择继续重新载入且未新增输入，仍会完整载入最新设计并清空旧撤销。**仍有提示限制**：连续发起多个重新载入可能产生保守但多余的「编辑内容已变化」提示，不代表此前成功的重新载入未生效。
- 切换表单／项目或关闭预览时，尚未发出的拖动仍按原加载状态提交一次；若期间设计已被修改而页面已离开该表单，则不保存并提示。拖动或排序冲突时可选择「放弃本次拖动」／「放弃本次排序」，随后恢复为已保存的位置或顺序；其他失败沿用原有提示并重新读取已保存内容。
- 状态按整个项目判断：字典、单位、访视、导入和整表／整项目复制等真实设计写入也会使旧状态失效。另有 26 个管理写入入口（项目资料、访视及其表单关系、字典／选项、单位及整表复制）校验项目身份，即确认这仍是原来加载的项目设计；同一身份下的普通修订变化不会新增管理页冲突审阅，但项目身份已替换时拒绝旧命令。新增访视／字典／单位、只追加导入和新项目操作按明确边界单独分类，不提供任意旧编号的绕过。授权、提案和历史记账不属于设计变化。产品 `.db` 导出不携带在线修订状态或触发器，导入／复制建立新状态；Agent 原有指纹、审批和重放协议保持不变。
- 管理页的编辑框、属性卡、已选来源、批量确认和排序均保留开始操作时的数据与状态标签。列表刷新不会给旧输入换上新标签；拒绝后仍保留输入，需要明确重新打开最新数据再操作。排序开始后若列表已在提交前更新，会明确提示本次未保存；已经提交的排序或选项变更仍会在原项目／登录有效时刷新列表，但不抢回后来选择或覆盖新草稿。快捷字典编辑若已提交却无法确认返回结果，会明确提醒核对、勿重复提交，而不误报保存失败。「项目信息」从同一次项目详情读取建立资料和 Logo 草稿，可使用「重新载入资料」确认替换；响应无法确认但操作已提交时禁止重复保存，先重新载入核对。较迟到达的保存或 Logo 读取不会清掉后来输入的内容或新选图片。这是恢复前置写入保护，**尚未提供 5 分钟快照、项目恢复按钮或完整恢复流程**；并发导入错绑问题已修复并通过 API／合成并发回归，但不代表真实浏览器、完整恢复流程或生产部署已经验收。
- 模板库与 Word 导入仍只追加内容，不要求旧页面状态标签；服务器会在读取可复用单位／字典编号前取得数据库写锁（同一时刻只允许一个写入者），避免绑定到被并发替换的内容。Word 文件解析在锁外进行；如果期间项目的多选规则改变，本次不新增导入内容，请重新上传、预览后再导入。模板源文件读取可能延长占锁；其他写入仍受现有 5 秒锁等待超时限制，超时可能失败。5 秒不是导入耗时上限，生产及最大输入的占锁时长尚未实测。
- **升级兼容性**：前后端及桌面包必须配套更新，发布前须适配外部调用方。19 个核心写入接口比较完整 `If-Match`，另 26 个管理写入接口在验证完整标签格式后只比较项目身份；标签都必须来自同一次数据读取的 `X-CRF-Design-Revision` 响应头（受保护的 204 响应也提供此头）。通过鉴权及资源／成员校验后，标签缺失返回 428 `PRECONDITION_REQUIRED`，失效或畸形返回 409 `STALE_STATE`；管理页排序的成员不合法时保留原有 400 错误，且不写入；没有接受缺失标签的兼容开关。旧页面请先保留未保存内容再更新，不自动取得最新状态重试。整表复制也须带来源列表的原标签；快捷新增字典／单位仍保留写入前后标签供连续性验证。启动升级会保守地使旧状态失效；回滚旧代码并不会继续执行新保护，不能只回退一侧或擅自删除状态表／触发器、重置项目身份和计数。

### 单个表单的横向表格限制

- 连续开启「横向表格标记」的字段合为一个横向表格；普通字段的两列布局不计入限制，允许放在横向表格前后。
- 正常表单最多保留一个横向表格。开关标记、拖拽或 Ctrl+↑/↓ 排序、快捷编辑、类型切换和草稿编辑若会新增横向表格，会立即提示并回退该次改动；此前未保存的名称、颜色等其他内容保留。
- 已有多个横向表格的旧表单不自动改写，可以保持或逐步减少数量，但不能增加；修复后也不能通过撤销/重做重新增加。模板、Word、项目导入及整表/整项目复制维持原有行为。
- 单条和批量删除的撤销共用 `POST /api/forms/{form_id}/fields/restore-batch`：在一次操作中恢复字段、顺序及必要的标签定义，整批成功或整批不写入，避免失败后只恢复一部分。

### 管理员正式留档

管理员工作台新增「备份与留档」入口。选择活动项目后，点击「新建正式留档」，核对服务器已保存的设计，填写独立的留档标签和备注，再点击「生成并保存双份原件」。只有 eCRF / aCRF 两份 Word 均成功生成并通过校验后，留档才算完成；普通用户编辑和普通 Word 导出维持原样，不会自动留档。

- **冻结内容**：项目设计、访视和关系、表单、字段定义和实例、字典及选项、单位，包含尚未放置到表单的字段库依赖。旧 OID 大小写、空值和顺序保留；不支持完整正式渲染的旧 `field` 表数据会明确拒绝，不会静默漏项。
- **版式与 Logo**：默认服务器自动列宽；可在本页预览下勾选表格并填写本次相对列宽。设置同时用于两份原件，不读取普通设计器的缓存，也不能取得其他浏览器的草稿、列宽或待保存标注。预览是只读设计结构，完整页眉、目录分页和版式以 Word 原件为准。预览后设计变化会要求重新核对，不自动覆盖或重新提交；留档标签不修改项目 CRF 版本或日期。
- **原件与请求核对**：历史下载返回当时保存的原始字节，详情展示设计、版式及每份原件的 SHA-256 校验值。文件丢失或校验失败会报错，不以重新生成的文档替代。生成请求结果不确定时，保留页面上的请求编号，先点击「查询请求状态」；仅显式重试复用同一请求，不自动重发。关闭页面不会撤销已经发出的生成。
- **权限与保留**：创建、列表、读取、下载、请求核对和整对删除均重新校验当前管理员。管理员可通过本页处理其他用户的项目，但不会获得普通设计器权限。手动留档不自动清理；项目移入回收站仍保留留档，最终彻底删除才在数据库提交成功后清理对应本地文件。整对删除不可恢复，并会失去快照比较和两份下载；清理失败会保留私有文件并告警，不猜测删除未知或共享文件。
- **私有存储与备份边界**：`CRF_STORAGE_DESIGN_HISTORY_PATH` 可指定私有目录，留空默认使用数据库同级 `design_history/`。不得与数据库本身、上传或静态资源目录重叠，不接受链接目录。产品的完整 / 用户 / 单项目 `.db` 导出均剥离历史、原件索引及请求状态；导入、合并和项目复制不会继承历史。这些交换文件不是系统灾备。保留历史需把原始运行数据库、上传文件及完整私有留档目录作为一套状态保护；本功能尚不提供完整系统备份、调度或恢复。更改目录不会迁移既有原件，应另行安排受控维护。
- **安全处理预算**：单请求 256 KiB、标签 100 / 备注 2000 字、累计显式列宽 4096 项；设计累计 50,000 行、规范化 JSON 32 MiB、Logo 5 MiB；每份 DOCX 64 MiB、双份合计 128 MiB、单份解压校验 256 MiB；一对渲染限时 300 秒、每应用进程同时一对、开始前至少 1 GiB 空闲。超限拒绝本次操作，不清除既有留档。这些是安全上限，不是生产容量保证；仍须单进程单实例运行。

> **平台能力与目录页码**：Windows 正式留档使用创建进程时绑定的自动回收组，接口要求 Windows 10 / Server 2016 及以上；缺少所需接口或属性时仍返回 `501 / BASELINE_PLATFORM_UNSUPPORTED`，不会回退到不受控启动。Windows 不启动外部目录预计算，两份原件保留非空备用页码、可更新的 Word 域及明确的更新目录提示。已验证原生进程回收、双原件、写入边界和实际无控制台包的私有渲染入口，不代表完整桌面 GUI、Word/WPS 或 macOS 实机验收。Linux 和普通 Word 导出保持原样。

### 历史差异对比与修订说明

管理员可在「备份与留档」中选择同一项目的两份留档，分别作为「比较起点」和「比较终点」，查看项目、访视、字段库及表单的设计差异，并单独下载 Word 修订说明。支持反向选择，不会按创建时间重排；新增、删除及起点/终点值都按所选方向解释。比较和报告都只读，不新建历史、不修改当前设计，也不改写已保存的 eCRF / aCRF 原件。

- **差异与统计**：区分新增、删除、属性修改和相对顺序移动，以及语义、版式、顺序、交付文件四类；单次插入不会把所有后续条目都计为移动。共享字段、字典、选项或单位的修改只计一次，同时列出受影响表单。可按表单和类别筛选；表单筛选仍保留项目、未放置字段库等全局差异，页面和 Word 均注明筛选范围及完整/筛选后条目数。
- **身份限制**：匹配依据是快照内的行键（数字编号），不是连续身份凭证。删除重建、导入和恢复可能复用或改变编号；OID 相同也不自动当作同一对象或重命名。有冲突或相似候选时会明确标记，请人工核对。
- **文件与版式**：设计校验值、版式来源和原件校验值分别显示。原件字节变化不等于语义变化，设计校验值也不是监管合规证明。数据快照缺少的文件和独立列宽会标注「未采集」，不当作删除；当前页面只选择已经实现的正式留档，定时快照和全系统备份生产功能仍未实现。
- **独立报告与安全边界**：Word 修订说明根据当前显示的记录方向、筛选和结果校验值生成，不是正式留档原件。比较和报告下载均重新校验当前管理员，并检查保留原件完整性；切换项目、离开页面或会话失效后，迟到结果不会触发下载。比较结果最多 20,000 条差异、8 MiB JSON，独立报告最多 16 MiB；超限明确拒绝，不静默截断。没有恢复、合并或批注改写原件的操作。

只读接口：`GET /api/admin/projects/{project_id}/design-baselines/comparison`，必填 `before_id`、`after_id`，可选 `form_id`、`category`；同路径的 `/report` 还须传入页面显示的 `result_hash`，以保证下载对应同一比较结果。

### Word 文档导出格式

导出的 Word 文档包含以下内容：

- **封面页**：试验名称、版本号、方案编号、中心编号、筛选号等信息
- **目录**：预渲染目录条目，打开即可查看与点击跳转；服务器装有 LibreOffice 时导出即带真实页码，否则显示非空回退页码并在 Word 更新域后校正
- **表单访视分布图**：矩阵表格显示表单与访视的关联关系
- **表单内容**：详细的表单字段定义和控件

## 生产部署（Linux / systemd）

适用于 Linux 服务器长期运行：服务由 systemd 托管，后台运行、崩溃自动重启、服务器重启后自动启动，日志统一进入 journald。

> 架构约束：后端使用 SQLite（WAL 模式）与单机内存限流，**只能单进程单实例运行**，不支持多副本横向扩展；也不要同时用 `python main.py` 手动启动多个实例，会造成数据库写冲突或端口占用。

### 前置准备（一次性）

```bash
# 1. 构建前端（后端托管 frontend/dist 静态文件）
cd frontend
npm ci && npm run build

# 2. 创建虚拟环境并安装后端依赖（脚本也会自动执行，此处可跳过）
cd ..
python3 -m venv backend/.venv-linux
backend/.venv-linux/bin/python -m pip install -r backend/requirements.txt

# 3. 安装文档渲染后端 LibreOffice（Word 导入原文截图必需；缺失时截图面板不可用，目录页码回退由 Word 域校正；安装后即时生效，截图无需重启服务）
sudo apt install -y libreoffice-writer-nogui fonts-noto-cjk   # Ubuntu/Debian；无 Windows 字体的服务器需一并安装中文字体
```

### 一键安装

```bash
sudo bash deploy/install-service.sh
```

首次运行会生成 `/etc/crf-editor/crf-editor.env`（自动填充随机的 `CRF_AUTH_SECRET_KEY`）并提示你编辑该文件：

```bash
sudo vi /etc/crf-editor/crf-editor.env   # 设置 CRF_ADMIN_BOOTSTRAP_PASSWORD（生产管理员初始密码）
sudo bash deploy/install-service.sh      # 再次运行完成安装
```

脚本会渲染 `deploy/crf-editor.service.template` 到 `/etc/systemd/system/crf-editor.service`，执行 `systemctl enable --now`，并打印服务状态。

### 手工安装（不用脚本时）

```bash
# 1. 准备环境变量文件（含 CRF_ENV=production、CRF_AUTH_SECRET_KEY、CRF_ADMIN_BOOTSTRAP_PASSWORD）
sudo mkdir -p /etc/crf-editor
sudo cp deploy/crf-editor.env.example /etc/crf-editor/crf-editor.env
sudo vi /etc/crf-editor/crf-editor.env

# 2. 渲染 systemd unit（把占位符换成实际路径）
APP_DIR="$PWD"
PY="$PWD/backend/.venv-linux/bin/python"
sed -e "s#__APP_DIR__#${APP_DIR}#g" -e "s#__PYTHON_BIN__#${PY}#g" \
    deploy/crf-editor.service.template | sudo tee /etc/systemd/system/crf-editor.service

# 3. 启用并启动
sudo systemctl daemon-reload
sudo systemctl enable --now crf-editor
```

### 日常运维

| 操作 | 命令 |
| --- | --- |
| 查看状态 | `systemctl status crf-editor` |
| 查看实时日志 | `journalctl -u crf-editor -f` |
| 重启 / 停止 | `systemctl restart crf-editor` / `systemctl stop crf-editor` |
| 日志保留策略 | `sudo journalctl --vacuum-time=30d` |

服务配置了 `Restart=always`，进程崩溃会自动拉起；日志默认占用系统磁盘，建议定期按上表清理。

### 对外暴露方式（二选一）

**方式 A：直接暴露端口**

保持 `/etc/crf-editor/crf-editor.env` 中 `CRF_SERVER_HOST=0.0.0.0`，在防火墙放行 `CRF_SERVER_PORT`（默认 8888）后直接访问 `http://<服务器IP>:8888`。

**方式 B：Nginx 反向代理（推荐公网使用）**

1. 把 `CRF_SERVER_HOST` 改为 `127.0.0.1`，使后端仅监听本机回环
2. 参考 `deploy/nginx/crf-editor.conf.example` 配置反向代理（含大文件上传 `client_max_body_size` 与长耗时接口超时），`nginx -t` 通过后 `nginx -s reload`
3. 若服务器已用 1panel / openresty 等面板占用 80/443，请通过面板的「网站」功能添加反代站点，而不是直接放置 Nginx 配置文件

> 提示：无论哪种方式，若之前用 `nohup` / `python main.py` 手动启动过实例，请先停掉再启用服务，否则会端口冲突。

**子路径部署（共享域名，例如 `/crf/`）**

当域名根路径已被其它站点占用、CRF 只能挂在子路径时：

1. 构建前端时带上子路径 base（懒加载资源才会带 `/crf/` 前缀，否则会串到根路径站点的同名资源）：
   ```bash
   cd frontend && VITE_BASE_PATH=/crf/ npm run build
   ```
2. Nginx 参考 `deploy/nginx/crf-editor.conf.example` 末尾的「子路径部署」注释段：
   ```nginx
   location = /crf { return 301 /crf/; }          # 裸路径重定向到带尾斜杠
   location /crf/ {
       proxy_pass http://127.0.0.1:8888/;         # 末尾斜杠「/」必需：剥掉 /crf/ 前缀再转发
       proxy_set_header Host $host;
       proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
       client_max_body_size 100m;
       proxy_read_timeout 600s;
   }
   ```
   前端所有 API 请求也会带 `/crf/api/...` 前缀，同样被该 location 剥掉前缀后到达后端 `/api/...`，后端无需任何改动；也不要再配置同域根路径的 `location /` 指向 CRF，避免资源串站。
   
   > 安全注意：`localStorage` 按「域名 + 端口」隔离、不按路径。若同域名根路径运行着其它站点，它能读取 CRF 的 `crf_token` 登录令牌。子路径部署前请确认同域其它站点可信，或改用独立子域名部署。

### 升级流程

```bash
git pull
cd frontend && npm ci && npm run build   # 子路径部署时改为：VITE_BASE_PATH=/crf/ npm run build
cd ../backend && <venv-python> -m pip install -r backend/requirements.txt
sudo systemctl restart crf-editor
```

### 备份

需要备份的状态数据：原始运行数据库（默认 `database/`，不是页面导出的交换文件）、`uploads/`（项目 Logo 等上传文件）、`CRF_STORAGE_DESIGN_HISTORY_PATH` 对应的完整私有目录（默认 `database/design_history/`）、`config.yaml` / `/etc/crf-editor/crf-editor.env`（配置与密钥）。私有留档目录的数据库索引与原件必须作为同一套状态保护。

SQLite 处于 WAL 模式时，直接拷贝 `*.db` 会漏掉 `-wal` / `-shm` 文件中的未合并数据。正确做法：在已确认的维护窗口先 `systemctl stop crf-editor` 再一致地保护数据库、上传和私有留档目录；`sqlite3 database/crf_editor.db ".backup '/备份路径/crf_editor.db'"` 可在线取得数据库一致副本，但单独执行不保证数据库与文件的跨资源一致性，不能当作完整留档灾备。本功能未实现完整系统备份或恢复服务。

### 卸载

```bash
sudo bash deploy/install-service.sh uninstall
```

脚本只停止并删除服务，**保留** `/etc/crf-editor/`、`database/`、`uploads/` 等数据与配置，便于日后重新安装。

上线前的安全收敛项（保留管理员初始化与审计、密钥轮换、多实例限制等）见下方「上线安全注意事项」。

## 每周 AI 辅助发布（GitHub Actions）

仓库提供一个发布专用的 GitHub Actions 工作流 `.github/workflows/weekly-release.yml`：每周一北京时间 05:00（UTC 周日 21:00）检查 `main` 上是否有未发布的实际代码变化，确认后调用外部 AI 判定升级幅度（功能升级 minor / 小修复 patch）并生成中文更新说明，随后以「版本提交 + 裸三段版本标签 + 中文 Release + GitHub 源码压缩包」的形式发布。**不含 Windows/Linux 可执行包，也不部署生产服务器。** 这是 2026-10-08 移除 Actions 后唯一的 workflow 例外，不恢复任何合并 CI / PR 门禁。

判定与发布逻辑由独立 CLI `backend/scripts/weekly_release.py` 实现（子命令 `plan` / `bump-versions` / `tree-hash` / `publish`），对应测试为 `backend/tests/test_weekly_release.py`（纯逻辑与 AI/扫描边界）、`test_weekly_release_git.py`（一次性本地 Git 仓库上的基线/事务/恢复）、`test_weekly_release_workflow.py`（workflow 装配契约）。

### 启用前配置（需操作者手动完成；实现或合并代码不等于启用发布）

在 GitHub 仓库 Settings → Secrets and variables → Actions 配置：

| 名称 | 保存位置 | 说明 |
| --- | --- | --- |
| `RELEASE_AI_API_URL` | Variables | HTTPS API **基础**地址；需要 `/v1` 前缀的网关要一并写上；不得内嵌凭据或查询参数，不得已含 `/chat/completions` 或 `/messages` 后缀 |
| `RELEASE_AI_MODEL` | Variables | 模型名称 |
| `RELEASE_AI_API_FORMAT` | Variables | `openai`（默认）或 `anthropic` 接口格式 |
| `RELEASE_AI_TIMEOUT_SECONDS` | Variables | 可选，正整数，默认 60，上限 600 |
| `RELEASE_AI_API_KEY` | Secrets（加密保存） | 请求密钥，仅规划作业的 AI 调用步骤可见 |
| `WEEKLY_RELEASE_ENABLED` | Variables | 发布开关；仅精确 `true` 时允许计划任务与手动发布 |

### 触发与判定

- 计划任务每周日 21:00 UTC（北京时间周一 05:00）运行；GitHub 定时为尽力而为，可能延迟，不保证准点。`WEEKLY_RELEASE_ENABLED` 非 `true` 时，计划任务在读取任何 AI 配置或密钥之前直接跳过。
- 手动运行（Actions → weekly-release → Run workflow）默认 `dry_run=true`：只做规划与验证，不写任何远端引用或 Release；**dry run 在确认存在净产品变更后仍可能把受控差异发送给外部 AI，不是离线检查**。`dry_run=false` 且开关开启时才真实发布。
- 比较「上一次成功发布的正式 Release」（排除 draft/prerelease）对应的源码树，而不是最近 7 天或任意最新标签：仅文档 / 测试 / 任务记录 / 发布工程文件变化时不触发发布、不调用 AI；清单文件只忽略应用自身三个版本字段的差异，依赖变化仍会触发；完整回退的变更不会因提交存在而发布。
- AI 只收到提交主题、文件统计与经筛选、密钥扫描、限长（单文件 4 KiB、差异总量 128 KiB、整体 256 KiB）的文本源码差异；`.env` 实例、真实配置、数据库、上传文件、截图、二进制与作者信息一律不外发，配置样例只发摘要并明确标注截断/省略。AI 输出被限制为固定 JSON 字段（超出即拒绝）；版本号由本地代码按三段整数运算（`0.4.9 → 0.4.10`、minor 归零修正号），AI 无法指定版本号。
- AI 判定上下文不足（`sufficient_context=false`）或存在破坏性变更（`breaking_change=true`）时停止发布，转人工处理；不会静默回退为 patch，也不会把失败的 AI 请求当作已通过审查。

### 失败与恢复

- 测试、构建、AI 或扫描任一失败：不产生任何远端写入。
- main 与标签推送成功但 Release 创建失败：保留「待恢复」状态（标签与版本提交已在远端），下次运行校验同一发布信封后补建 Release，不会重复升版本、不会再次询问 AI；恢复期间 main 上的新提交不会被混入该版本。
- 标签冲突、多个待恢复版本、手工创建的版本标签、清单版本与已发布版本漂移等情况一律停止并转人工；绝不 force push、不改分支保护、不自动删除标签或 Release。

### 紧急停止与注意事项

1. 将 `WEEKLY_RELEASE_ENABLED` 置为 `false` 或禁用本 workflow（阻止新运行）；
2. 到 Actions 页取消**所有运行中和排队中**的发布运行，并确认其已实际停止；
3. 核对远端 main / 标签 / Release 状态，判断发布是已完成还是处于待恢复。

注意：仅修改开关不会取消已开始的运行，也不会回滚已发布内容；取消可能与进行中的 API 请求竞争。任何删除或回滚都是需单独确认的高风险操作。

- 普通 Variables 不会被打码；若 API 端点本身含敏感信息，应改用 Secret 方案，不要把凭据放进 URL。
- 公开仓库的计划任务在 60 天无仓库活动后可能被 GitHub 自动停用；fork 默认不运行定时任务。届时手动重新启用或手动触发即可。
- 本 workflow 不部署生产服务器；生产升级仍按「生产部署」章节执行。

## 上线安全注意事项

- 生产环境首次空库启动或发现保留管理员不可用时，系统会使用 `CRF_ADMIN_BOOTSTRAP_PASSWORD` 自动创建 / 修复保留管理员账号；该密码必须在受控环境中提供，且上线后应立即轮换或重置。
- 上线后应立即审计保留管理员账号是否存在、密码是否已完成接管、以及该账号是否仅在受控环境可访问。
- 部署前应轮换仓库中的历史 `auth.secret_key`，并只通过 `CRF_AUTH_SECRET_KEY` 注入新密钥。
- 若升级为多实例部署，当前单机内存限流不再足够，需要替换为共享存储限流方案。

## MCP 受控编辑工具（Agent 访问）

项目属主可以通过标准 MCP（Model Context Protocol）把十个受控编辑工具交给 AI 代理使用：

- 只读工具：`crf_list_projects` / `crf_get_project_outline` / `crf_get_form_detail` / `crf_search_field_definitions` / `crf_get_reference_impact`
- 写工具：`crf_add_form_field` / `crf_update_form_field_instance` / `crf_reorder_form_fields` / `crf_preview_shared_definition_change` / `crf_apply_shared_definition_change`

**凭据发放（属主操作）**：普通用户选中项目后打开顶栏「设置」，在「当前项目」一行点击「Agent 授权」，在弹出的「Agent 访问」窗口中发放 agent 凭据（只读 / 读写，有效期 1–168 小时，每项目同时最多 20 个）。未选择项目时入口禁用，管理员设置中不提供该入口；关闭设置、切换或删除项目、退出登录或会话过期时「Agent 访问」窗口随即关闭并清除一次性令牌。令牌只在发放时显示一次，支持复制；凭据可随时软吊销。agent 凭据（`crfag_` 前缀）与浏览器登录令牌互不通用，且只对发放它的项目生效。

**写操作安全机制**：

- 本地写工具（新增/实例补丁/重排/共享预览）携带 `request_id` 幂等身份：同一 `request_id` + 相同参数只会重放既有结果，绝不二次写入；同一 `request_id` 携带不同参数 → 409 `IDENTITY_REUSED`（必须换新 `request_id`）。响应超时后适配器至多做一次固定查询：`POST /api/agent/operations/{request_id}` 携带原工具名与参数——命中返回原结果信封；`IDENTITY_REUSED` 表示该调用未执行（换新 `request_id`）；`UNKNOWN_OUTCOME`（无结果）不是失败证明，用同一 `request_id` 重试即可。共享变更的「应用」以服务端 `change_id` 为幂等身份，超时未知时用同一 `change_id` 重试该工具，不新建提案。适配器绝不自动换新身份重做。
- 写入前校验 `expected_project_fingerprint`（项目内容指纹）；浏览器侧并发修改会让指纹失效并拒绝写入（409）。
- 共享字段定义的批量变更走「预览 → 属主审批 → 应用」三步：提案 10 分钟内有效，批准绑定展示内容摘要，字段被浏览器侧再修改后旧提案自动失效；每项目凭据只能应用自己创建的提案。属主列表与详情中的执行状态来自服务端持久化应用证据（未执行 / 已执行），不把内部命令完成误标为已应用。
- 「Agent 访问」窗口宽度上限跟随视口（桌面保持 860px 上限，窄屏不越出屏幕），长摘要/影响内容在自身区域内换行或滚动。
- Agent 经 MCP 修改数据后，已打开的网页工作台不会自动更新（无推送/轮询），需点击顶栏「刷新数据」。

**stdio 适配器**：`agent_bridge/` 提供官方 MCP SDK 的 stdio 适配器（封闭工具白名单、启动即做工具 schema 格式与本地引用校验、1 MiB 响应限长、HTTPS 强制、无自动重试），安装与客户端接线说明见 `agent_bridge/README.md`。

**凭据与审计隔离**：agent 凭据、操作与审计三张表是服务器私有状态，不进入任何数据库导出副本（导出后自动剥离并 VACUUM），也不随项目复制 / 导入 / 合并继承。

## 测试

### 后端
```bash
cd backend
python -m pytest
```

测试会话自动隔离到系统临时目录（数据库、上传、截图与 Word 导入临时路径全部重定向，会话结束自动清理）；配置来源同样隔离：测试进程不读取仓库根的真实 `config.yaml`，也不继承开发者 shell 中的 `CRF_*` 配置变量（conftest 强制设置的三项除外），全新检出无需 `config.yaml` 或预置数据库即可直接运行全部后端测试。

覆盖率统计（仅统计、不设门槛）：
```bash
cd backend
python -m pytest --cov=src --cov=main --cov-report=term-missing:skip-covered
```

### 前端
```bash
cd frontend
npm test                    # node --test tests/*.test.js && vitest run（任一失败即失败）
npm run test:component      # 仅运行 vitest 组件挂载测试
node --test tests/*.test.js # 仅运行 node:test 源码级回归测试
```

两套测试互不重叠、可独立运行：
- `tests/*.test.js`：`node --test` 源码级回归测试（平铺在 `tests/` 根目录）
- `tests/component/**/*.spec.js`：vitest + @vue/test-utils + happy-dom 组件挂载测试（真实渲染组件并断言交互，共享 `tests/component/setup.js` 全局注册与 mock 约定；含 Vue 警告门禁——测试期间出现任何 Vue 警告（含卸载阶段）即判该用例失败，实现于 `tests/component/vueWarnGate.js`）

组件测试还覆盖登录、管理员用户/项目/回收站与机构维护、字典/字段/单位列表编辑，以及设计器表单管理和字段快编。使用真实组件点击与输入，只模拟 API、确认框和排序等外部边界；这不代替真实浏览器或后端权限验证。

组件测试还通过 `tests/component/testClock.js` 防止宿主系统时间回拨导致 Vue 丢弃模拟点击；只约束测试内真实 `Date.now` 的倒退，显式假时钟测试仍可控制时间，应用运行时与测试运行配置均不受影响。回归用例见 `tests/component/testClock.spec.js`。

当前仓库中：
- `backend/tests/` 存放后端 pytest 测试（`test_*.py` 模块 + `conftest.py` + `helpers.py`），并包含部分 `hypothesis` 属性测试；其中 `test_weekly_release.py` / `test_weekly_release_git.py` / `test_weekly_release_workflow.py` 覆盖每周发布的净变更判定、AI 配置与载荷边界、密钥扫描门禁、Git 原子发布事务、待恢复状态机与 workflow 装配契约
- `frontend/tests/` 存放前端测试：`tests/` 根目录平铺的 node:test `.test.js` 源码级回归测试（含 `testProperty.js`），另加 `tests/component/` 下的 vitest 组件挂载测试文件（`.spec.js` + 共享 `setup.js` + `vueWarnGate.js`），覆盖设计器 / 访视预览 aCRF 标注几何、持久化与拖动接线、设计器预览拆分后的父/子接线与两个新组件（`DesignerWordPreview` / `DesignerAcrfAnnotation`）的挂载行为、访视预览弹窗拆分后的父/子接线与 `VisitFormPreviewDialog` 挂载行为（含走完整「访视流程 → 列表 → 预览」路径的集成回归）、导入 Word 向导与设计器就绪桥、字段实例复制、复选字段类型契约、OID 字符集校验接线、单位 / 访视右侧属性卡、管理端机构弹窗编辑，以及 `useApi` 会话令牌竞态守卫等契约
- 预览 / 导出严格表格字段一致性可通过 `backend/scripts/compare_word_table_parity.py` 对比浏览器预览 JSON 与导出的 `.docx`

### 提交前检查（pre-commit 门禁）

仓库提供版本化的 `.githooks/pre-commit` 钩子，在每次 `git commit` 前自动执行四道检查（目标几秒内完成，不运行测试套件与构建）：

1. gitleaks 暂存区密钥扫描（规则与 allowlist 见仓库根 `.gitleaks.toml`；gitleaks 或该配置文件缺失时钩子直接失败并拦截提交）；
2. `git diff --cached --check` 空白错误与冲突标记检查；
3. 对暂存的 `.py` 文件逐个执行 `python3 -m py_compile` 语法检查；
4. 本机存在 `ruff` 时对暂存 `.py` 文件执行 `ruff format --check`（未安装则提示一行并跳过，安装后自动启用）。

启用方式（每台开发机执行一次）：

```bash
git config core.hooksPath .githooks
```

注意事项：

- 该配置写入 `.git/config`，对本仓库的**所有 worktree 共享**——在任一 worktree 启用后，其他 worktree 的提交同样经过该钩子。
- 使用前需安装 gitleaks：从 [gitleaks GitHub Releases](https://github.com/gitleaks/gitleaks/releases) 下载对应平台的单个二进制文件，放置为 `~/.local/bin/gitleaks`（确保 `~/.local/bin` 在 PATH 中）。
- `git commit --no-verify` 可在紧急情况下绕过钩子，但仅限紧急使用，不得日常使用；gitleaks 误报请按 `.gitleaks.toml` 的 allowlist 流程处理。

### 后端代码格式化（ruff format）

后端使用 [ruff](https://docs.astral.sh/ruff/) 的格式化器统一代码风格（仅 format，不启用任何 lint 规则）：

- 版本固定在 `backend/requirements-dev.txt`（`ruff==0.16.10`）；配置见 `backend/ruff.toml`（行宽 120、双引号）。
- 格式化与检查：

```bash
cd backend && python -m ruff format .          # 格式化
cd backend && python -m ruff format --check .  # 仅检查（退出码 1 表示存在待格式化文件；其他非零表示运行/配置错误）
```

- 2026-10-09 已用一次只改格式不改语义的提交统一 `backend/` 全部 Python 文件（134 个文件，其中 17 个同时统一了历史 CRCRLF 行尾）；该提交登记在仓库根 `.git-blame-ignore-revs`，执行以下命令后 `git blame` 会自动跳过它，保持行级历史可读：

```bash
git config blame.ignoreRevsFile .git-blame-ignore-revs
```

- 提交前钩子的第 4 道检查依赖 PATH 中存在 `ruff`：未安装时跳过并提示一行，安装后自动启用；待格式化（退出码 1）与运行出错（其他非零）分别报错。

## 参与贡献

1. Fork 本仓库
2. 创建特性分支 (`git checkout -b feature/AmazingFeature`)
3. 提交更改 (`git commit -m 'feat: 添加某个功能'`)
4. 推送到分支 (`git push origin feature/AmazingFeature`)
5. 创建 Pull Request

## 许可证

本项目采用 PolyForm Strict License 1.0.0 许可证，仅限非商业用途。详见 LICENSE 文件。

## 联系方式

如有问题或建议，请提交 Issue 或 Pull Request。
