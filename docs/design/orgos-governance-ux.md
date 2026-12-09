# OrgOS 领域治理交互规范与跨端一致性（Governance UX & Parity）

Status: **Active target standard (v1.0.0)**  
Last verified baseline: `main @ ef9aad6`  
Scope: `apps/web/` 业务交互层与 `desktop/macos/` 启动器壳层

OrgOS 是一个**可问责的自主 AI 组织运行时**，前端只是展示与交互层，权限、审批、预算、状态机迁移与证据校验均由服务端权威控制（见 [AGENTS.md](../../AGENTS.md)）。本规范将 OrgOS 的核心领域不变量转化为明确的前端与桌面端交互契约，避免界面误导操作者或绕过治理边界。

---

## 1. 诚实展示原则（Truthfulness & Non-Fabrication）

1. **区分登记状态与实时心跳**  
   - `AgentWorkStatus` 呈现的是 Agent Registry 的 `status` 字段，**不代表实时运行心跳**。组件必须保留说明文案或 `title` 提示，不得使用误导性的“在线 / 刚刚活跃”文案。
2. **区分建议评分与权威决策**  
   - 调度候选分数（Dispatch `score`）、经验质量评估分（Assessment `score/100`）、岗位能力盘点计数均属于**诊断/参考事实**，绝不可渲染成“已授权”“已通过审批”或“自动发布”。
   - 必须明确展示支撑依据（如 `reasons`、`dimension_scores_json`、`integrity_status`）。
3. **诚实呈现截断与分页边界**  
   - 当列表受查询上限限制（如 `limit=100`）或聚合接口返回 `summary.is_complete === false`（如 `/operations` 单源 250 条上限）时：
     - 指标副标题必须注明口径（如 `最近 100 条范围内`）。
     - `is_complete === false` 时必须在列表上方显示 Warning Banner，列出截断来源（`truncated_sources`），提示用户缩小筛选范围，**严禁将截断数字伪装成全量总数**。
4. **未计价成本不伪装为零成本**  
   - 当 `total_cost_micros` 为 `null` / `undefined` 或存在 `unpriced_runs > 0` 时，必须显示 `未计价` 并单独标出待计价运行数，禁止回退显示 `$0.0000`。
5. **所有权威状态均以后端返回为准**  
   - 写操作（审批、任务状态迁移、拒绝、归档、暂停）必须等待服务端响应后再更新最终状态；禁止对高风险或审批类操作做“先假设成功”的乐观更新（Optimistic UI）。

---

## 2. 多租户与组织切换安全（Organization Context Isolation）

遵循 P2/P3 跨页与隔离要求，**所有组织级页面**在切换 `orgId` 时必须严格执行四步契约：

1. **立即清空旧组织状态**：在发起新组织请求之前，同步重置列表、汇总计数、当前选中详情、评估快照、恢复案例和表单草稿，确保屏幕上**绝对不会在加载期间残留上一个组织的数据**。
2. **竞态防覆盖（Request Sequencing）**：使用递增序列号（`const requestId = ++sequence.current`）或 `AbortController`，丢弃任何迟到的旧组织响应。
3. **同步 URL 参数**：切换组织后同步更新 URL 查询参数（如 `?orgId=...`），同时清除仅属于旧组织的详情参数（如 `taskId`、`experienceId`、`recoveryCaseId`），避免刷新后出现跨租户 404/403 死链。
4. **无权限 / 401 / 403 清晰降级**：
   - `401`：提示在顶部 API 身份栏配置有效的短时 Bearer Token。
   - `403`：明确提示当前身份无权访问该组织或操作，不暴露跨组织资源是否存在。

---

## 3. 人工审批、决策与并发冲突（HITL & Optimistic Concurrency）

### 3.1 内容哈希与动作绑定可见性

- **AI 计划审批（`/planning`）**：审批前必须展示计划摘要、假设（`assumptions`）、风险（`risks`）、任务依赖列表及 `content_hash`。若用户在草稿中修改了内容，界面必须明确提示“修改将生成新哈希，原有审批不适用”。
- **ToolCall 审批（`/tools` & `/execution`）**：必须展示 `tool_code`、`tool_version`、`risk_level`、`input_json`（只读脱敏格式）、`input_hash` 与审批有效期（`approval_expires_at`）。
- **审批人/授权边界透明**：如果某个动作需要人工审批（如高风险任务进入 `needs_attention` 等待运行审批、Skill Candidate Policy 的双人审批规则或 Skill Release 发布审批），界面应通过明确的状态标签与原因说明解释边界，而不是隐藏入口或绕过治理。

### 3.2 拒绝、归档与高危操作的必填理由

- 拒绝经验（`reject`）、归档经验（`archive`）、拒绝计划/工具调用、暂停组织运行（`paused=true`）、人工裁决恢复案例等操作，必须提供理由输入框：
  - 前端与服务端双重校验非空（`reason.trim().length > 0`），空白时禁用提交按钮并给出清晰引导。
  - 遵循服务端字数限制（如 `maxLength={2000}`），显示剩余/已输入字符数提示。
  - 失败时保留用户输入，不丢失审计依据。

### 3.3 乐观并发冲突（HTTP `409 Conflict`）标准处理

针对携带 `expected_version`（如 Experience 审核/归档、Recovery Case 裁决）或 `expected_status`（如 Task 状态迁移）的写接口：

- 操作按钮下方以 `12px` 辅助文案标明当前操作锚定的版本/状态（例如：`当前操作基于版本 v2；若期间发生并发修改，服务端将拒绝过期写入`）。
- 一旦服务端返回 `409`：
  - 在操作区上方渲染 Danger Banner，明确告知“记录已被其他操作或系统更新，当前页面状态已过期”。
  - 提供一键 **“重新加载最新状态”** 按钮，刷新后保留用户草稿或提示重新核对再提交。
  - **禁止**自动重试覆盖或静默吞掉 `409`。

---

## 4. 异常、`unknown_outcome` 与证据恢复交互（Failure & Recovery UX）

OrgOS 将“失败”与“结果待核实（`unknown_outcome`）”视为一等公民状态：

1. **严禁对 `unknown_outcome` 提供草率的一键重放**  
   - 当 Worker 崩溃或下游超时导致外部副作用状态不明确时，界面必须用 Warning 语义醒目标注 `结果待核实`，说明“下游外部系统可能已经执行，系统不会自动重放”。
   - 引导操作者遵循标准恢复路径：**查看原有 `ToolCall ID` 与幂等键上下文 → 提交可核验的下游证据（Evidence）→ 核对哈希链完整性（`chain_valid`）→ 执行显式恢复裁决**。
2. **证据展示规范（Reference-Only Evidence）**  
   - 无论是在 `/tasks` 生命周期时间轴、`/tools` 恢复案例还是 `/capabilities` 经验详情中，证据仅展示受控引用元数据（`source_type`、`source_id`、`SHA-256` 哈希、时间戳、操作者），不渲染原始未消毒的外部 HTML 或敏感凭据。
   - 若服务端返回证据完整性异常（`incomplete` / `failed` 或 `chain_valid === false`），必须在详情顶部以 Warning / Danger 区块警示，且不得将不完整证据渲染为“已验证”。

---

## 5. 能力进化与记忆的视觉分层（P3+ Capability Evolution & Memory）

为防止用户混淆学习产物与可执行权限，界面必须在标题、徽章与治理边界条中严格区分五类对象：

| 对象 | 视觉定位 | 必须展示的关键锚点 | 不可跨越的交互边界 |
|---|---|---|---|
| **Experience（执行经验）** | 学习与复盘素材 | `experience_type`、`status`、`v{version}`、`confidence`、来源 `Run ID`、证据引用条数 | 接受经验不等于发布技能 |
| **Assessment（质量评估）** | 不可变诊断快照 | `score/100`、`integrity_status`、维度分、评估时间、系统归因（`ce1-quality-engine`） | 不允许前端填写或覆盖分数；高分不触发自动发布 |
| **Skill Candidate（候选技能）** | **不可执行声明式提案** | `r{revision}`、`status`、`candidate_policy_version`、来源经验跳转链接、`revision.content_hash` | 必须标注“非可执行提案 / 不授予 Tool 权限” |
| **Released Skill（P3.5 规划）** | 不可变版本化能力包 | 版本号、发布时间、显式授权 Agent 列表、撤销/回滚入口 | 禁止“一键赋予全部 Tool 权限” |
| **Memory（P3.3 规划）** | 作用域上下文资产 | 类型（`fact / preference / procedure / context`）、作用域（`Agent-private / user-private / org-shared / session`）、过期时间、版本/替代关系 | 明确区分私人/组织共享作用域；Memory 不等于能力证明 |

---

## 6. 跨工作台深链与上下文返回契约（Cross-Surface Handoff）

当用户从 `/operations`、`/tasks` 或 `/capabilities` 跳转至关联工作台处理事项时，统一遵守以下 URL 参数规范：

| 参数名 | 用途 | 适用路由 |
|---|---|---|
| `orgId` | 显式传递组织上下文，避免落地后切错组织 | 全部路由 |
| `tab` | 指定页内初始 Tab（`/?tab=...` 历史链接自动重定向） | `/planning`、`/execution`、`/organization`、`/capabilities` |
| `selected` / `taskId` | 定位具体任务（任务页内嵌分派与执行入口，执行页自动选中最近 Run） | `/tasks`、`/execution`（`/dispatch?taskId=` 自动重定向至 `/tasks?selected=`） |
| `runId` | 定位具体执行记录 | `/execution`、`/tools` |
| `proposalId` | 定位具体 AI 计划提案 | `/planning` |
| `recoveryCaseId` | 定位具体异常恢复案例 | `/execution?tab=recovery`（`/tools?recoveryCaseId=` 自动重定向） |
| `experienceId` | 定位具体执行经验（支持从 Candidate 就地打开来源经验） | `/capabilities` |
| `returnTo` | 返回路径（携带原筛选条件与选中项） | `/execution` 等上下文子流 |

**安全约束（防开放重定向）**：解析 `returnTo` 时必须在前端做相对路径白名单校验（仅允许以已知工作台内部路径开头，如 `/tasks`、`/tasks?...`、`/operations`、`/capabilities`，严禁接受 `http://`、`https://` 或 `//` 外部跳转）。

---

## 7. macOS 桌面启动器（`desktop/macos`）与 Web 端一致性规范

OrgOS macOS App（`OrgOSLauncher`，SwiftUI + `WKWebView`）与 Web Console（Next.js）构成“原生外壳 + Web 工作台”的双层体验，遵循以下对齐与职责划分：

### 7.1 职责边界

- **macOS 原生壳层负责**：本地运行时基础设施状态（Docker Desktop、Supervisor 守护进程、API 连通性、Workspace 连通性）、本地启停、诊断日志查看、以及写入 macOS Keychain 的模型 Provider 配置（`SettingsView`）。
- **Web Workbench 负责**：全部组织经营、任务调度、执行治理、工具审批与能力进化业务。
- **不重复造轮子**：原生壳层不复制业务面板；Web 端不伪造宿主机 Docker/Supervisor 状态。

### 7.2 视觉与交互对齐标准

| 维度 | 规范要求 | 当前差异与修正项 |
|---|---|---|
| **品牌标识色** | 与 Web `--orgos-brand` (`#285C43`) 对齐：`Color(red: 0.157, green: 0.361, blue: 0.263)` | 当前 `LauncherModel.swift` 使用 `(0.13, 0.30, 0.21)`（`#214D36`），后续修改启动器时统一为 `#285C43` |
| **原生材质与控件** | 严格遵循 Apple HIG：使用 `.regularMaterial`、SF Symbols、`.borderedProminent`、系统默认字族与间距，不强行用 CSS 模拟非原生按钮 | 已基本符合，继续保持 |
| **字号基线** | 原生状态指示器与辅助标签不低于 `11pt`（正文/说明 `12pt–13pt`，标题 `17pt–19pt`，日志等宽 `11pt`） | 当前状态胶囊和页脚使用 `10pt`，建议微调至 `11pt–12pt` 提升 Retina 外接屏可读性 |
| **状态点语义色** | 连通/健康：绿色；检测中/等待：琥珀橙；不可用/故障：红色（与 Web `Success / Warning / Danger` 保持一致） | 已基本符合 |
| **密钥与安全文案** | `SettingsView` 必须持续明示“API Key 保存到 macOS 钥匙串，不写入普通配置文件”，输入框使用 `SecureField` | 已实现，不得弱化 |
| **窗口与加载态** | 最小窗口 `900 × 620`（与 Web Tablet/Desktop 断点无缝衔接）；`WorkspaceWebView` 加载期间展示半透明遮罩与清晰错误回退，不阻塞底部诊断与重启按钮 | 已实现，继续保持 |
