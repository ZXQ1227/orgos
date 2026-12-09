# OrgOS Workbench — 信息架构、布局模板与核心组件规范

Status: **Active target standard (v1.0.0)**  
Last verified baseline: `main @ ef9aad6`  
Scope: `apps/web/` 全部工作台页面与共享组件

---

## 1. 信息架构与导航体系（Information Architecture）

OrgOS Web Console 采用统一的 **左侧持久导航栏（WorkbenchSidebar）+ 顶部上下文栏（Topbar）+ 单一主内容区** 壳层结构（`WorkbenchShell`）。

### 1.1 规范导航分组与路由地图

| 导航分组 | 入口名称 | 路由 / Tab | 核心职责 | 推荐唯一图标语义 |
|---|---|---|---|---|
| **工作** | 总览 | `/` | 组织总览、快速开始引导、待处理事项 Top 5、Agent 状态与近期任务 | `home` |
| | 待办 | `/operations` | 跨领域聚合待办（审批、分派、任务/执行异常、恢复、成本） | `inbox` |
| | 目标与计划 | `/planning` | 经营目标管理（`?tab=goals`）、AI 计划草案生成、内容哈希绑定审批与任务落地（`?tab=plans`） | `target` |
| | 任务 | `/tasks` | 统一任务创建、全生命周期主从检视、内嵌可解释分派、启动执行、验收与证据时间轴 | `clipboard-list` |
| | 执行 | `/execution` | Durable AgentRuns（`?tab=runs`）、`unknown_outcome` 异常恢复（`?tab=recovery`）；「预算与治理」收拢为右侧抽屉（`?drawer=governance` / `?tab=governance`） | `play-circle` |
| | 能力进化 | `/capabilities` | 经验审核、确定性质量评估、Skill Candidates（经验详情与 Candidate 终审以 `lg` 侧边抽屉呈现；后续 Skill Release / Memory 作为页内 Tab 接入） | `sparkles` |
| **组织与配置** | 组织与 Agent | `/organization` | 部门与岗位架构（`?tab=structure`）、Agent 名册与能力验证（`?tab=agents`）；新建表单与单 Agent 工具权限以侧边抽屉呈现 | `building` |
| | 工具与授权 | `/tools` | Tool Registry 摘要卡、Agent 显式 Tool Grants 与调用记录；点击工具滑出 Schema/配置/调用抽屉 | `shield-check` |

> **历史路由兼容**：`/?tab=goals|tasks|organization|agents`、`/dispatch`（含 `?taskId=`）以及 `/tools?recoveryCaseId=` 均保留客户端重定向至对应收敛路由。
> **导航演进规则**：未来新增 P3.3（Memory）或 P3.5（Skill Release）界面时，优先作为 `/capabilities`（能力进化）内的一级 Tab 接入，避免侧栏超过 10 个顶层入口造成认知过载。

### 1.2 壳层固定区域规范

1. **Brand Header（侧栏顶部）**  
   展示 `O` 圆角品牌标（`--orgos-brand`）+ `OrgOS` 标识 + 环境/阶段徽章（如 `BETA`）。点击返回 `/` 指挥中心。
2. **Organization Switcher（组织切换器）**  
   - 必须抽离为统一共享组件（如 `<OrganizationSwitcher />`），严禁在每个页面复制粘贴 `<label className="company-switcher">` JSX。
   - 始终置于侧栏品牌区正下方，明确当前操作的租户/组织边界。
3. **API Identity Bar（认证身份栏与抽屉）**  
   - 对应 `apps/web/app/auth-token-bar.tsx` 与 `WorkbenchShell` 顶栏胶囊触发器。
   - 未设置 Bearer Token 时，在页面顶部以 Warning 横幅提示“未设置短时 Bearer Token，业务 API 将返回 401”；已设置时完全收起顶部横幅，仅在顶栏右侧展示紧凑绿点按钮「API 身份」，点击滑出侧边抽屉更换或清除 Token，不侵占首屏垂直高度。
4. **Topbar（顶部上下文栏）**  
   - 左侧：面包屑（全大写英文域路径 + 当前页面中文名，如 `ORGOS / WORKSPACE / 能力进化中心`）。
   - 右侧：环境标识 + 页面级全局动作（如上下文返回链接 `返回任务工作台`）+ `返回公司指挥中心`。
5. **Runtime Environment Footer（侧栏底部）**  
   展示当前本地运行环境标签（`本机运行环境 · OrgOS Runtime`），与业务数据状态清晰区分。

---

## 2. 五类标准页面模板（Page Archetypes）

任何新页面必须匹配以下五种布局模板之一，保持一致的视觉重心和扫描路径：

### 模板 A：Executive Overview（总览型 — 如 `/`）
- **结构**：`PageHeader`（含单一主按钮 CTA）→ 4 列 KPI 卡片行 → 引导/状态条（可选）→ 双栏 1:1 业务摘要卡片 → 全宽近期工作表格 → 底部权威声明脚注（`footer-note`）。

### 模板 B：Attention Queue / Inbox（待办队列型 — 如 `/operations`）
- **结构**：`PageHeader`（含刷新按钮）→ 4 列严重度统计卡（总量 / 紧急 / 高 / 普通与低）→ 队列面板（多维筛选芯片行 + 截断警告 Banner + 按优先级排序的列表项 + 分页 `加载更多`）。
- **单条队列项结构**：左侧严重度状态点（`8px`）+ 中间主信息区（分类/类型/时间元信息 + 标题 + 一句话描述 + 状态与 `Run ID`）+ 右侧优先级徽章与明确行动链接（如 `前往审批 →`）。

### 模板 C：Master–Detail Inspector（主从检视型 — 如 `/tasks`、`/execution`、`/tools` 恢复案例）
- **结构**：`PageHeader`（含返回上下文链接与刷新）→ 可选 4 列概要 KPI → 双栏主从区：
  - **左栏（Sticky List）**：`minmax(300px, 0.85fr)`，含搜索/状态筛选芯片与可滚动记录列表（`max-height: calc(100vh - 180px)`）。选中项使用 `--orgos-surface-selected` + `--orgos-brand-border`。
  - **右栏（Detail Workspace）**：`minmax(0, 1.45fr)`，依次为：详情标题与状态徽章 → 事实摘要网格（3–4 列 `surface-soft` 键值块）→ 下一步治理动作区（Next Step Callout）→ 分段证据/时间轴/交付物列表。
- **未选中态**：右栏展示居中空态提示（说明左侧选择后可查看的关键信息与可执行动作）。

### 模板 D：Governance Review & Proposal（治理评审型 — 如 `/planning`、`/dispatch`、`/capabilities`）
- **结构**：`PageHeader` → 4 列概要 KPI → **置顶治理边界声明（Governance Boundary Callout）** → Tab 切换区（如 `执行经验` / `Skill Candidates`）→ 筛选条 + 2 列卡片网格 → 展开/独立详情评审面板（含理由输入框、版本并发提示、只读证据引用列表）。

### 模板 E：Registry & Policy Configuration（目录与策略配置型 — 如 `/tools`、`/execution` 治理 Tab）
- **结构**：上下文选择器（选择 Agent / Run）→ 2 列资源卡片网格（含 Schema/风险/审批标记与授权开关）→ 独立策略表单卡（预算、并发上限）→ 隔离的 **Danger Zone**（如“组织紧急暂停”，红色描边与必填原因）。

---

## 3. 核心组件规范（Component Specifications）

### 3.1 页面头部（PageHeader）

- 统一使用左右对齐的 Flex 布局（移动端自动纵向堆叠），底部留白 `24px`。
- 左侧依次包含：英文全大写眉标（`11px`, `eyebrow`）→ 页面主标题 `<h1>`（`28px`）→ 一句话定位说明（`14px`, `--orgos-muted`）。
- 右侧放置不超过 **2 个**页面级操作（1 个主操作 `primary-button` + 1 个次操作 `secondary-button`，如“刷新数据”）。

### 3.2 按钮体系（Buttons）

禁止在页面中使用无类名的裸 `<button>` 标签；所有可点击按钮必须明确属于以下变体之一：

| 变体 | 视觉规则 | 典型场景 | 约束 |
|---|---|---|---|
| **Primary** | 填充 `--orgos-brand`，白字，圆角 `8px`，`height: 36px`（紧凑 `32px`），字号 `13px`，字重 `600` | 创建目标、批准执行、确认分派、运行质量评估、验收通过 | 单个面板或弹窗内最多 **1 个** Primary 按钮 |
| **Secondary** | 白底，边框 `1px solid var(--orgos-line-strong)`，文字 `--orgos-ink-secondary`，悬停 `--orgos-surface-hover` | 刷新数据、退回待执行、取消、加载更多、查看详情 | 默认通用操作按钮 |
| **Ghost / Text Link** | 透明底无边框，文字 `--orgos-brand`，字重 `600`，悬停下划线或柔色底 | 卡片右上角 `查看全部 →`、跨页返回 `← 返回任务工作台`、`查看来源经验 →` | 不可用于破坏性或高风险写操作 |
| **Subtle Danger** | 背景 `--orgos-danger-bg`，边框 `--orgos-danger-border`，文字 `--orgos-danger-ink` | 拒绝经验、拒绝计划、归档、取消运行、撤销授权 | 必须紧邻取消/安全操作，或配合必填原因 |
| **Solid Danger** | 背景 `--orgos-danger-ink`，白字 | 不可逆高危确认（如确认暂停全组织运行） | 仅用于二级确认或显式高危区域 |

**按钮状态规范**：
- `disabled`：`opacity: 0.48; cursor: not-allowed;`；禁止仅靠灰色样式而不加原生 `disabled` 属性。
- `busy / loading`：按钮保持禁用并切换明确进行中文案（如 `提交中…`、`处理中…`、`正在加载…`），防止重复提交。

### 3.3 统一状态徽章与风险标签总表（Status Taxonomy）

> **强制约束**：消除目前 `.pill`、`.status`、`.agent-work-status`、`.priority-label`、`.risk-tag` 五套各自为政的样式命名与配色。所有后端枚举必须按下表统一呈现：

| 业务域 | 后端状态枚举 | 规范中文文案 | 语义色系 | 视觉形态 |
|---|---|---|---|---|
| **Task** | `backlog` | 待规划 / 待分派 | Neutral | Pill |
| | `ready` | 待执行 | Success（柔色）或 Info | Pill |
| | `running` | 执行中 | Info | Pill + 状态点 |
| | `review` | 待验收 | Warning | Pill |
| | `blocked` | 受阻 | Danger | Pill |
| | `done` | 已完成 | Success | Pill |
| | `failed` | 失败 | Danger | Pill |
| | `cancelled` | 已取消 | Neutral | Pill |
| **AgentRun / ToolCall** | `awaiting_approval` | 待审批 | Warning | Pill + 状态点 |
| | `queued` | 排队中 | Warning | Pill + 状态点 |
| | `running` | 执行中 | Info | Pill + 状态点 |
| | `retry_wait` | 等待重试 | Retry | Pill + 状态点 |
| | `completed` | 已完成 | Success | Pill |
| | `unknown_outcome` | **结果待核实** | **Warning（强描边）** | **Pill + 警示点（禁止标红冒充确定失败）** |
| | `failed` | 失败 | Danger | Pill |
| | `rejected` | 已拒绝 | Neutral / Danger（按语境） | Pill |
| | `cancelled` | 已取消 | Neutral | Pill |
| **Experience** | `pending_review` | 待审核 | Warning | Pill |
| | `accepted` | 已接受 | Success | Pill |
| | `rejected` | 已拒绝 | Danger | Pill |
| | `archived` | 已归档 | Neutral | Pill |
| **Skill Candidate** | `draft` | 草稿 | Neutral | Pill |
| | `in_review` | 待评审 | Warning | Pill |
| | `approved_for_evaluation` | 已批准评估 | Info | Pill |
| | `evaluated` | 已评估 | Info / Success | Pill |
| | `approved` | 已批准（未发布） | Success | Pill |
| | `rejected` | 已拒绝 | Danger | Pill |
| | `superseded` | 已被替代 | Retry | Pill |
| **Agent Registry** | `active` / `enabled` | 已启用 | Success | `AgentWorkStatus`（含非心跳说明） |
| | `ready` / `idle` | 就绪 / 空闲 | Success / Neutral | `AgentWorkStatus` |
| | `running` / `busy` | 执行中 | Info | `AgentWorkStatus` |
| | `paused` | 已暂停 | Warning | `AgentWorkStatus` |
| | `inactive` / `disabled` | 未启用 / 已停用 | Neutral | `AgentWorkStatus` |
| | `failed` / `error` | 异常 | Danger | `AgentWorkStatus` |
| **Capability Tag** | `verified && active` | `{code} {n}/5 · 已验证` | Success | Tag（`6px` 圆角） |
| | `!verified && active` | `{code} {n}/5 · 待验证` | Warning | Tag |
| | `!active` | `{code} {n}/5 · 已停用` | Neutral + 删除线 | Tag |

### 3.4 KPI 指标卡片（MetricCard）

- 每行固定 `4` 列（`repeat(4, minmax(0, 1fr))`，中等屏 `2` 列），间距 `12px–16px`。
- 内部垂直三段式：
  1. 指标名（`12px–13px`, `--orgos-muted`）
  2. 核心数字（`28px`, `--orgos-ink`, `tabular-nums`，缺失时显示 `—` 而非 `0`）
  3. 范围/口经说明（`12px`, `--orgos-muted`，如 `最近 100 条范围内`、`非可执行提案`）。
- 仅在“紧急待办 / 异常数量 > 0”时允许对数字使用 `--orgos-danger-ink`，`0` 时保持中性 `--orgos-ink`。

### 3.5 筛选条与 Tab 导航（Tabs & Filter Chips）

- **页面内主视图切换（Tabs）**：优先采用下划线式 Tab（底部 `2px solid var(--orgos-brand)`）或分段容器（`.workbench-subnav`），同一页面内只保留一套 Tab 视觉形态，并在标签右侧用等宽数字显示当前计数。
- **多维筛选（Filter Chips）**：选中态统一采用 `--orgos-brand-soft` 背景 + `--orgos-brand-border` 边框 + `--orgos-brand` 加粗文字；提供明确的 `aria-label` 分组名称（如 `aria-label="事项类型"`、`aria-label="优先级"`）。

### 3.6 治理提示与状态横幅（Callout / Banner）

| 类型 | 视觉风格 | 用途 |
|---|---|---|
| **Governance Boundary** | `--orgos-surface-soft` 底色 + 左侧 `3px solid var(--orgos-brand)` 竖条 | 说明权限/能力/发布边界（例如“Candidate 不会授予 Tool 权限”） |
| **Warning / Truncation** | `--orgos-warning-bg` + `--orgos-warning-border` + `--orgos-warning-ink` | 汇总截断提醒（`is_complete=false`）、未计价提醒、组织即将超预算 |
| **Danger / Pause** | `--orgos-danger-bg` + `--orgos-danger-border` + `--orgos-danger-ink` | 组织已暂停运行、API 错误、409 并发冲突、完整性校验失败 |
| **Success Notice** | `--orgos-success-bg` + `--orgos-success-border` + `--orgos-success-ink` | 操作提交成功确认（带 `role="status"`） |

### 3.7 表单、输入与校验（Forms & Reason Inputs）

- 输入框与下拉框统一高度 `36px–38px`，圆角 `8px`，字号 `13px–14px`，边框 `--orgos-line-strong`，聚焦态边框 `--orgos-brand-border` + `box-shadow: 0 0 0 3px var(--orgos-focus-ring)`。
- 涉及审核/拒绝/归档/暂停的理由文本框（`<textarea>`）：
  - 明确标明“（拒绝时必填）”或“（必填）”。
  - 必须显式配置 `maxLength`（如 `2000`）并在右下角或标签旁提示字数上限。
  - 校验未通过或提交报错时，**绝不可清空用户已输入的理由草稿**。

### 3.8 证据、哈希与代码展示（Evidence & Monospace Blocks）

- 证据列表采用结构化行展示：`source_type` 标签 + `source_id`（等宽）+ `SHA-256` 截断哈希（如前 16–20 位 + `…`，`title` 属性保留完整值，推荐提供一键复制）。
- JSON 输入/输出与日志 `<pre>` 块：背景 `--orgos-surface-soft`，边框 `1px solid var(--orgos-line)`，圆角 `8px`，`max-height: 240px`，`overflow: auto`，字号 `12px` 等宽字体，`white-space: pre-wrap; overflow-wrap: anywhere;`。

### 3.9 空态、加载态与局部降级态（Empty / Loading / Partial Error）

- **首次加载**：骨架屏或简洁居中加载提示（说明正在加载的业务域，如“正在汇总组织待办…”），禁止白屏闪烁。
- **正常空态**：居中柔和文案，说明“为什么为空”以及“下一步可以去哪里”（附行动按钮或链接，如“当前没有待处理事项。组织运行平稳，队列保持安静。”）。
- **局部降级（Partial Failure）**：当补充接口失败（如单个 Agent 的能力接口失败，参照 `apps/web/app/organization/page.tsx`）时，仅在对应卡片内渲染局部错误条（`agent-capability-error`），**严禁整页崩溃或阻断核心快照展示**。

### 3.10 侧边抽屉（SideDrawer）

二级设置面板、新建/登记表单与不打断列表上下文的详情审查统一采用 `apps/web/components/side-drawer.tsx`（基于原生 `<dialog>` 右侧滑出）：

- **三档宽度**：`sm`（`440px`，新建表单与 API 身份配置）、`md`（`560px`，预算与治理、Agent 工具权限、工具详情与调用）、`lg`（`680px`，经验详情、Candidate 评估与终审）；`<= 720px` 自动全宽。
- **结构与滚动**：固定顶栏（眉标 + 标题 + 状态徽章 + 关闭）+ 内部独立滚动主体（`overscroll-behavior: contain`，兼容 macOS `WKWebView`）+ 可选固定操作底栏。
- **叠层与安全**：借助原生 `<dialog>` top-layer，抽屉内触发的 `ReasonDialog` 自动叠于抽屉上方；请求进行中（`busy=true`）锁定 Esc 与遮罩关闭；报错时不关闭抽屉也不清空草稿；切换 `orgId` 时立即关闭并清空抽屉上下文。
