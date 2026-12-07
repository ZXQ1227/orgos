# OrgOS Design System v1 — 品牌视觉、Design Tokens 与基础语言

Status: **Active target standard (v1.0.0)**  
Last verified baseline: `main @ ef9aad6`  
Scope: `apps/web/` 与 `desktop/macos/` 视觉层

---

## 1. 设计哲学：Quiet Operational Precision（沉静秩序感）

OrgOS 不是对话式 AI 玩具，也不是炫技型科幻仪表盘，而是**面向自主 AI 组织的可问责操作系统（Accountable Operating System for Autonomous AI Organizations）**。

用户打开 OrgOS 时，往往处于高信息密度的管理与治理场景：审阅 AI 生成的计划、核验任务分派依据、审批高风险工具调用、排查结果待核实（`unknown_outcome`）的异常恢复、评估经验与候选技能。因此，OrgOS 的视觉与体验必须满足以下五项核心原则：

1. **事实先于修饰（Authority & Truthfulness First）**  
   界面必须诚实传达服务端事实与权威边界。不伪造实时心跳、不隐藏截断数据、不把诊断评分渲染成授权凭证。
2. **沉静的高信息密度（Calm Editorial Density）**  
   以温润的鼠尾草浅灰画布（Warm Sage Canvas）、纯白卡片表面和克制的深松绿（Forest Pine）作为日常底色。常态保持低噪、克制、耐看；唯有审批阻塞、风险升级、结果待核实与故障时，才用高辨识度语义色吸引注意力。
3. **风险对称的交互阻力（Risk-Proportional Friction）**  
   低风险浏览、筛选和跨页跳转应零阻碍、瞬时响应；涉及权限、预算、计划审批、拒绝、归档、组织暂停和异常重放的高风险操作，必须通过视觉层级、必填理由和显式确认制造恰当阻力。
4. **证据与边界随处可见（Traceable Provenance Everywhere）**  
   版本号（`v2`）、修订号（`r1`）、内容哈希（`SHA-256`）、责任人、风险上限（`risk_ceiling`）与治理边界提示是 OrgOS 的一等视觉元素，而非藏在角落的调试信息。
5. **跨工作台连续上下文（Cross-Surface Continuity）**  
   所有页面共享同一套空间骨架、排版节奏与交互语法。用户从运营待办跳入任务工作台、调度、执行控制台、工具沙箱或能力进化中心时，应感受到在同一个操作系统内无缝穿行。

---

## 2. 色彩系统与语义 Design Tokens

> **强制规则**：所有新增或修改的样式必须引用 `--orgos-*` CSS 自定义属性，禁止在页面或组件中直接写十六进制色值。现有 `globals.css` 和页面内 `<style jsx>` 中的分散色值（如 `#315d45`、`#2f7654`、`#2e5b3b`、`#426b4c`、`#ddd`、`#777`）均视为 **Deprecated**，应在触及对应模块时逐步收敛至本表。

### 2.1 画布与表面色（Surfaces & Neutrals）

延续 Workbench 2.0 的温润鼠尾草灰与纯白层级，同时修复部分辅助灰文字对比度不足（WCAG AA < 4.5:1）的问题：

| Token | 规范色值 | 用途说明 | 对比度说明（白底 `#FFFFFF`） |
|---|---|---|---|
| `--orgos-canvas` | `#F5F7F4` | 应用主画布背景（Warm Sage Canvas） | — |
| `--orgos-sidebar` | `#FBFCFA` | 左侧导航栏背景 | — |
| `--orgos-surface` | `#FFFFFF` | 一级卡片、表格、面板、弹层主表面 | — |
| `--orgos-surface-soft` | `#F8FAF7` | 次级嵌套卡片、KPI 内部区块、代码块底色 | — |
| `--orgos-surface-hover` | `#F0F4F0` | 导航项、列表行、次级按钮悬停态底色 | — |
| `--orgos-surface-selected` | `#F2F7F3` | 主从视图（Master–Detail）选中行底色 | — |
| `--orgos-line` | `#E4EAE4` | 标准容器边框、侧栏与顶栏分割线 | — |
| `--orgos-line-subtle` | `#EEF2EE` | 列表项内部分割线、表格行分隔线 | — |
| `--orgos-line-strong` | `#CFDAD0` | 表单输入框边框、次级按钮边框、强调描边 | — |
| `--orgos-ink` | `#1D2922` | 主标题、核心指标、重要正文（深墨绿灰） | 14.9:1 (AAA) |
| `--orgos-ink-secondary` | `#46564C` | 常规正文、表格主内容、次级按钮文字 | 7.6:1 (AAA) |
| `--orgos-muted` | `#5F6E64` | 辅助说明、表单标签、次要元数据（替代过浅的 `#748078` / `#9aa39c`） | 5.1:1 (AA) |
| `--orgos-subtle` | `#748279` | 仅用于非关键装饰性标签、禁用态文本、占位符（不可用于关键说明正文） | 3.9:1（仅大字/非关键） |

### 2.2 品牌色（Brand — Forest Pine）

将历史代码中分散的 7 种绿色收敛为唯一规范阶梯：

| Token | 规范色值 | 用途说明 |
|---|---|---|
| `--orgos-brand` | `#285C43` | 主品牌色：主按钮填充、激活导航文字、关键链接、Logo 底色、进度条填充 |
| `--orgos-brand-hover` | `#204B36` | 主按钮悬停态、深色强调态 |
| `--orgos-brand-active` | `#193C2B` | 主按钮按下态 |
| `--orgos-brand-soft` | `#EAF2EC` | 激活导航项底色、品牌图标容器底色、选中筛选芯片底色 |
| `--orgos-brand-border` | `#9BBCA6` | 选中筛选芯片描边、高亮任务边框、表单聚焦边框 |
| `--orgos-focus-ring` | `rgba(40, 92, 67, 0.24)` | 统一键盘焦点外环（配合 `2px solid var(--orgos-brand)`） |

### 2.3 语义状态色（Semantic Status）

用于任务生命周期、Run 状态、工具调用、经验与候选状态、Toast/Banner 反馈。**永远不可仅靠颜色表达状态**，必须同时提供文字标签或图标。

| 语义 | 文字 Token / 色值 | 背景 Token / 色值 | 边框 Token / 色值 | 状态点 Token / 色值 | 典型场景 |
|---|---|---|---|---|---|
| **Success / Ready** | `--orgos-success-ink`: `#26613F` | `--orgos-success-bg`: `#EAF5EE` | `--orgos-success-border`: `#CBE4D3` | `--orgos-success-dot`: `#3C8C5D` | `done`、`completed`、`active`、`ready`、`accepted`、`verified`、健康在线 |
| **Info / Running** | `--orgos-info-ink`: `#2C5985` | `--orgos-info-bg`: `#EDF4FB` | `--orgos-info-border`: `#C9DDF2` | `--orgos-info-dot`: `#3E7BB6` | `running`、`in_progress`、同步中、只读信息提示 |
| **Warning / Attention** | `--orgos-warning-ink`: `#8A5618` | `--orgos-warning-bg`: `#FDF5E6` | `--orgos-warning-border`: `#EED9B3` | `--orgos-warning-dot`: `#C9852E` | `awaiting_approval`、`queued`、`pending_review`、`in_review`、`paused`、`unknown_outcome`、截断警告、高优先级 |
| **Danger / Critical** | `--orgos-danger-ink`: `#9E3C31` | `--orgos-danger-bg`: `#FDF0EE` | `--orgos-danger-border`: `#F0CBC5` | `--orgos-danger-dot`: `#C95245` | `failed`、`blocked`、`rejected`、`critical` 风险、权限拒绝、组织紧急暂停、完整性校验失败 |
| **Retry / Transition** | `--orgos-retry-ink`: `#62478A` | `--orgos-retry-bg`: `#F3EFF9` | `--orgos-retry-border`: `#DDD2EE` | `--orgos-retry-dot`: `#8364B0` | `retry_wait`、版本替代 `superseded` |
| **Neutral / Terminal** | `--orgos-neutral-ink`: `#525E56` | `--orgos-neutral-bg`: `#EFF2F0` | `--orgos-neutral-border`: `#DDE3DF` | `--orgos-neutral-dot`: `#86938A` | `backlog`、`draft`、`cancelled`、`archived`、`inactive`、`disabled`、`idle` |

### 2.4 风险等级与优先级专属映射

| 维度 | `low` | `medium` / `normal` | `high` | `critical` |
|---|---|---|---|---|
| **Risk Level**（岗位风险上限 / 任务与工具风险） | Success 语义（低风险） | Info 语义（中风险） | Warning 语义（高风险） | Danger 语义（关键风险） |
| **Inbox Priority**（运营待办优先级） | Neutral 语义（低优先级） | Brand/Success 淡色（普通） | Warning 语义（高优先级） | Danger 语义（紧急） |

### 2.5 深色模式策略（Dark Mode Readiness）

- **当前状态**：`Light Theme` 为 v1 唯一官方支持主题（`color-scheme: light`）；`Dark Theme` 处于 **Planned** 状态。
- **架构要求**：因为所有组件必须仅使用语义 Token（如 `--orgos-surface`、`--orgos-ink`），禁止硬编码 `#ffffff` 或 `#000000`，确保未来切换 `[data-theme="dark"]` 时无需重写业务组件。

---

## 3. 字体与排版系统（Typography）

> **关键整改项**：当前仓库 `workbench-ui.css` 与 `globals.css` 中普遍存在 `8px / 9px / 10px / 11px` 极小字号，在普通桌面显示器与中文渲染下可读性极差，且 `globals.css` 引用了未加载的 `Manrope` 字体。本规范正式建立**以 14px 正文 / 12px 辅助信息为基线**的可读排版体系。

### 3.1 字体栈（Font Stacks）

```css
--orgos-font-sans: "Inter", ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont,
  "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
--orgos-font-mono: "JetBrains Mono", ui-monospace, "SFMono-Regular", Menlo, Monaco,
  Consolas, "Liberation Mono", monospace;
```

- **禁止**在 CSS 中引用未通过 `next/font` 或 `@font-face` 加载的外部字体名（如已废弃的 `Manrope`）。
- **必须使用 `--orgos-font-mono` 的场景**：UUID / 短 ID（如 `Run 8f2a1c0b`）、`SHA-256` 哈希、版本号与修订号（`v2` / `r1`）、错误代码（`error_code`）、工具代码（`python_sandbox`）、JSON Schema / 输入输出快照、命令行诊断日志。

### 3.2 字号阶梯（Type Scale）

| 层级 Token | 字号 | 行高 | 字重 | 字距 | 用途 |
|---|---|---|---|---|---|
| `--orgos-text-display` | `28px`（响应 `clamp(24px, 2.1vw, 28px)`） | `1.25` | `700` | `-0.03em` | 页面主标题 `<h1>`（Hero / Section Title） |
| `--orgos-text-metric` | `28px` | `1.15` | `700` | `-0.03em` | 顶部 KPI 卡片核心数字（必须启用 `tabular-nums`） |
| `--orgos-text-h2` | `18px` | `1.35` | `650` | `-0.015em` | 详情主标题（如任务详情 / 经验详情标题） |
| `--orgos-text-h3` | `15px` | `1.4` | `650` | `-0.01em` | 面板标题（`panel-heading h2`）、卡片标题 |
| `--orgos-text-body` | `14px` | `1.6` | `400 / 500` | `0` | 页面副标题、主正文、表单输入、列表标题、导航项（`13.5px–14px`） |
| `--orgos-text-body-sm` | `13px` | `1.55` | `400 / 500` | `0` | 卡片描述、表格正文、按钮文字、筛选标签、Banner 说明 |
| `--orgos-text-meta` | `12px` | `1.5` | `400 / 600` | `0` | **常规可读信息下限**：表头、时间戳、元信息、徽章（Pill）、辅助说明、脚注 |
| `--orgos-text-eyebrow` | `11px` | `1.3` | `700` | `0.08em` | **仅限全大写英文眉标与分组标签**（如 `ORGOS / WORKSPACE`、`BETA`、`EXPERIENCE DETAIL`） |

**硬性禁止规则**：
- 禁止任何可见中文文本或正文信息使用 `< 12px` 字号。
- 禁止出现 `8px`、`9px`、`10px` 字号（新代码严禁使用；存量样式逐步升级）。

### 3.3 数字与中英混排规范

- **等宽数字**：所有 KPI、统计计数、成本金额（`$0.0420`）、Token 数、评分（`86/100`）、熟练度（`4/5`）、进度百分比、时间轴日期必须启用 `font-variant-numeric: tabular-nums`。
- **中英与数字间距**：中文与英文/数字之间在文案中保留半角空格（例如：`最近 100 条`、`Run 8f2a1c0b`、`版本 v2`），但标点符号紧贴文本（不留多余空格）。
- **长标识符换行**：哈希、Run ID、工具名、URL 等必须设置 `overflow-wrap: anywhere` 或单行省略 `text-overflow: ellipsis`（配合 `title` 属性显示完整值），严禁撑破卡片或 Grid 列宽（Grid 子项默认设 `min-width: 0`）。

---

## 4. 间距、布局栅格、圆角与阴影

### 4.1 间距比例尺（4px Base Grid）

所有间距优先取 `4px` 的整数倍（仅极细微调允许 `2px`）：

| Token | 值 | 典型用途 |
|---|---|---|
| `--orgos-space-1` | `4px` | 图标与徽章内边距、紧密元信息间距 |
| `--orgos-space-2` | `8px` | 标签组 gap、按钮组 gap、表单标签与输入框间距 |
| `--orgos-space-3` | `12px` | 紧凑卡片内边距、KPI 卡片网格 gap、列表项上下内边距 |
| `--orgos-space-4` | `16px` | 常规面板区块间距、双栏 Grid gap、表单字段间距 |
| `--orgos-space-5` | `20px` | 标准面板内边距（`panel-card`）、页面头部下边距 |
| `--orgos-space-6` | `24px` | 主区块之间垂直间距、弹层内边距 |
| `--orgos-space-8` | `32px` | 桌面端主内容区左右内边距（`padding-inline`） |
| `--orgos-space-10` | `40px` | 主内容区底部留白、空状态上下留白 |

### 4.2 应用壳层与容器宽度（Unified Shell Geometry）

> **修复现有不一致**：当前 `workbench-ui.css` 的 `.content` 最大宽度为 `1500px`，而 `/operations` 和 `/capabilities` 各自写了 `1180px`。规范统一如下：

| 区域 | 尺寸规范 | 说明 |
|---|---|---|
| 左侧边栏（Desktop） | `248px`（固定 sticky `100vh`） | `<= 960px` 收缩为 `216px`；`<= 720px` 转为顶部流式导航栏 |
| 顶部栏（Topbar） | 高度 `56px`（sticky `z-index: 20`） | 半透明毛玻璃 `rgba(255, 255, 255, 0.92)` + `backdrop-filter: blur(12px)` |
| 主内容区容器 | `max-width: 1360px`，左右 padding `32px`（移动端 `16px`） | **所有工作台页面必须使用统一容器宽度**，消除切页跳动；窄阅读型表单卡片内部自行限制 `max-width: 720px` |
| Master–Detail 比例 | `minmax(300px, 0.85fr) minmax(0, 1.45fr)` | 用于 `/tasks`、`/execution`、`/tools` 恢复案例等主从检视页；`<= 960px` 自动堆叠为单列 |

### 4.3 响应式断点（Breakpoints）

| 断点名 | 条件 | 布局行为 |
|---|---|---|
| **Desktop Wide** | `>= 1280px` | 完整 248px 侧栏 + 4 列 KPI + 3 列卡片/Agent 网格 + 双栏 Master–Detail |
| **Desktop Standard** | `1024px – 1279px` | 248px 侧栏 + 4 列 KPI + 2 列卡片网格 + 双栏 Master–Detail |
| **Tablet / Compact** | `721px – 1023px` | 216px 侧栏 + 2 列 KPI + 1–2 列卡片 + Master–Detail 退化为上下单列 |
| **Mobile / Narrow** | `<= 720px` | 侧栏转为顶部折叠/换行导航，KPI 为 2 列，所有复杂栅格退化为单列，操作按钮自动换行 |

### 4.4 圆角与层级阴影（Radius & Elevation）

| Token | 值 | 用途 |
|---|---|---|
| `--orgos-radius-xs` | `6px` | 风险标签、状态徽章（方形标签）、代码片段 |
| `--orgos-radius-sm` | `8px` | 按钮、输入框、下拉框、筛选芯片、子卡片 |
| `--orgos-radius-md` | `12px` | 一级面板卡片（`panel-card`）、KPI 卡片、组织切换器、Agent 身份卡 |
| `--orgos-radius-lg` | `16px` | 模态框、抽屉、大型工作区容器 |
| `--orgos-radius-pill` | `9999px` | 状态胶囊（`pill`）、状态指示点、进度条轨道 |

**层级阴影（克制原则：优先用 `1px solid var(--orgos-line)` 界定边界，阴影仅用于柔和抬升）**：

| 层级 | Token | 值 | 用途 |
|---|---|---|---|
| **Level 0 (Flat)** | `none` | `none` | 次级嵌套区块（`surface-soft`）、表格、筛选栏 |
| **Level 1 (Card)** | `--orgos-shadow-sm` | `0 2px 8px rgba(27, 48, 34, 0.04)` | 一级卡片、KPI 卡片、组织切换器 |
| **Level 2 (Popover / Sticky)** | `--orgos-shadow-md` | `0 8px 24px rgba(27, 48, 34, 0.08)` | 下拉菜单、悬浮提示、弹窗/Drawer |

**Z-Index 阶梯**（禁止随意编写 `z-index: 9999`）：
- `--orgos-z-sticky: 10`（页面内 sticky 列表/表头）
- `--orgos-z-topbar: 20`（顶部导航栏与 API 身份栏）
- `--orgos-z-dropdown: 30`（下拉与弹出菜单）
- `--orgos-z-modal: 40`（对话框与抽屉）
- `--orgos-z-toast: 50`（全局通知）

---

## 5. 图标与动效规范（Iconography & Motion）

### 5.1 图标规范

- **现状问题**：当前 `workbench-shell.tsx` 使用 Unicode 字符（`⌂`、`◎`、`☷`、`▦`、`✳`、`◉`、`✧`、`▶`、`⌘`），其中 `☷` 重复用于 3 个导航项，`✳` 重复用于 2 个导航项，且在 macOS/Windows/Linux 间基线和粗细不一致。
- **目标标准**：
  - 统一采用 **1.5px 描边线框 SVG 图标**（推荐封装轻量内部 `<Icon />` 组件，风格对齐 Lucide / SF Symbols）。
  - 尺寸阶梯：`16px`（导航项、按钮内联、表内操作）、`18px`（卡片图标、Banner 提示）、`24px`（空状态、启动器状态）。
  - 颜色继承 `currentColor`，禁止使用花哨多色渐变图标。
  - **一路由一图标原则**：侧栏中每个导航入口必须拥有唯一语义图标，禁止重复复用同一符号表示不同业务域。
  - 装饰性图标必须标记 `aria-hidden="true"`；纯图标按钮必须提供 `aria-label`。

### 5.2 动效规范

OrgOS 的动效服务于**状态反馈与空间定向**，追求敏捷、低干扰：

| Token | 时长 | 缓动函数 | 适用场景 |
|---|---|---|---|
| `--orgos-duration-fast` | `120ms` | `cubic-bezier(0.2, 0, 0, 1)` | 按钮 hover/active、导航项高亮、聚焦态切换 |
| `--orgos-duration-base` | `180ms` | `cubic-bezier(0.2, 0, 0, 1)` | Tab 切换、筛选展开、卡片选中态 |
| `--orgos-duration-slow` | `240ms` | `cubic-bezier(0.16, 1, 0.3, 1)` | 详情抽屉、模态框进出 |

- **克制约束**：禁止使用弹性抖动（bounce）、大面积视差、霓虹流光或装饰性心跳动画。仅 `running` 运行中状态点允许柔和呼吸动效（opacity `0.45 → 1`）。
- **无障碍兜底**：全局样式必须包含 `@media (prefers-reduced-motion: reduce)`，将非必要过渡和动画收敛至 `0.01ms`。
