# OrgOS 前端样式架构、可访问性与增量迁移指南

Status: **Active target standard (v1.0.0)**  
Last verified baseline: `main @ ef9aad6`  
Scope: `apps/web/` 样式组织、组件拆分、可访问性与验收流程

本指南面向开发 OrgOS Web Console 的人类工程师与 AI Coding Agents，确保 [design-system-v1.md](./design-system-v1.md) 和 [components-and-layout.md](./components-and-layout.md) 的规范能够平稳落地，不再新增样式债务。

---

## 1. 样式架构收敛规则（Ending CSS Fragmentation）

当前 `apps/web/` 存在 4 种混杂的样式写法：`globals.css`（单行压缩历史样式）、`workbench-ui.css`（Workbench 2.0 样式）、4 个页面的 `<style jsx>`（`tasks` / `capabilities` / `planning` / `operations`）以及 `auth-token-bar.tsx` 的内联 `style={{...}}`。

### 1.1 新代码强制约束

1. **Token 单一事实源**：所有颜色、圆角、阴影、字号与间距必须引用 `--orgos-*` CSS 自定义属性，禁止在页面或组件中写死新的十六进制色值（如 `#315d45`、`#edf0ed`）。
2. **禁止单行压缩 CSS**：所有 CSS 文件保持标准多行可读格式，禁止再向 `globals.css` 追加单行压缩规则。
3. **禁止随意扩张 `<style jsx>` 与内联 `style={{...}}`**：
   - 跨页面复用的模式（页头、KPI 卡片、状态胶囊、筛选芯片、组织切换器、治理横幅、空态、错误态）必须抽取到 `apps/web/components/` 与共享样式表，禁止在多个 `page.tsx` 中重复编写同名或近义规则。
   - 仅当存在运行时动态数值（如进度条百分比 `width: ${pct}%`）时允许使用内联 `style`。
4. **禁止引用未加载字体**：不得写入 `Manrope` 等未实际引入的字体家族名。
5. **严格遵守分层边界**：`apps/web/` 仅做展示与交互，禁止直接访问数据库或绕过 `apps/web/lib/api.ts`（`apiFetch`）发起未经认证代理的业务请求；前端控制不能替代服务端权限与审批校验。

### 1.2 推荐目录与组件演进结构

在不引入重型第三方 UI 框架的前提下，建议 `apps/web/` 沿以下轻量结构演进：

```text
apps/web/
  app/
    tokens.css               # (Planned T1) 单一 Design Token 定义源（:root --orgos-*）
    workbench-ui.css         # 壳层、排版基线与公共组件样式（逐步吸收/淘汰 globals.css）
    globals.css              # (Deprecated) 历史阶段遗留样式，禁止新增规则，随迁移清空
    layout.tsx
    page.tsx
    operations/page.tsx
    capabilities/page.tsx
    planning/page.tsx
    tasks/page.tsx
    dispatch/page.tsx
    execution/page.tsx
    tools/page.tsx
  components/
    workbench-shell.tsx      # 统一侧栏与顶栏壳层
    organization-switcher.tsx# (Planned T2) 抽离共享的组织切换器组件
    page-header.tsx          # (Planned T2) 统一页头（eyebrow / h1 / subtitle / actions）
    status-badge.tsx         # (Planned T2) 统一任务/Run/工具/经验/候选/风险徽章
    governance-banner.tsx    # (Planned T2) 治理边界 / 截断警告 / 并发冲突 / 暂停横幅
    agent-work-status.tsx    # Agent 登记状态组件
    agent-identity-card.tsx  # Agent 身份与能力卡
    icons.tsx                # (Planned T3) 统一 1.5px 线框 SVG 图标集
  lib/
    api.ts                   # 统一认证代理请求封装
```

> **依赖克制原则**：与 [AGENTS.md](../../AGENTS.md) 第 8 节一致，保持前端依赖最小化。当前 `apps/web/package.json` 仅依赖 `next`、`react`、`react-dom`；除非经过明确评估并更新锁文件，不随意引入庞大的组件库或 CSS-in-JS 运行时。

---

## 2. 可访问性与键盘操作标准（WCAG 2.1 AA）

1. **语义地标与标题层级**：
   - 每个页面仅有一个 `<h1>`（位于页面头部），其下按 `<h2>` → `<h3>` 严格递增，禁止跳过层级或仅为调大字号滥用 `<h1>`。
   - 保持 `<aside>`（侧栏）、`<header>`（顶栏）、`<main>`（主内容）、`<nav>`（导航组）、`<article>`（独立记录卡）语义完整。
2. **对比度要求**：
   - 常规文字（`< 18px`）与背景对比度 `>= 4.5:1`；大号标题/KPI 与 UI 控件边框 `>= 3:1`。
   - 所有状态徽章与风险标签均需满足上述对比度（直接采用 [design-system-v1.md](./design-system-v1.md) 第 2.3 节已校对的语义色）。
3. **键盘可达性与焦点样式**：
   - 所有交互元素必须使用原生 `<button>` 或 `<a href>`，禁止使用可点击的 `<div>` / `<span>` 代替按钮。
   - 统一保留清晰可见的 `:focus-visible` 外框（`outline: 2px solid var(--orgos-brand); outline-offset: 2px;`），严禁无替代方案地写 `outline: none`。
   - 弹层/详情面板打开和关闭时需提供明确关闭按钮并支持 `Escape` 键关闭（新开发弹窗强制要求）。
4. **屏幕阅读器与动态反馈**：
   - 筛选芯片组、切换组织 `<select>`、纯图标按钮必须提供 `aria-label`。
   - 成功通知使用 `role="status"`（`aria-live="polite"`），错误与并发冲突横幅使用 `role="alert"`。
   - 装饰性状态点与图标标注 `aria-hidden="true"`。

---

## 3. 存量债务增量迁移策略（Incremental Migration）

严禁在功能 PR 中顺带进行无规划的“全站视觉大重写”。遵循 **“新代码 100% 合规 + 触达模块顺手收敛 + 分阶段专项清债”** 策略：

| 阶段 | 迁移目标 | 范围与验收标准 | 状态 |
|---|---|---|---|
| **T1：Token 与字号基线统一** | 抽出 `apps/web/app/tokens.css` 落地规范色阶与 `>= 12px` 字号变量；统一所有页面内容容器 `max-width: 1360px`；清理 `Manrope` 引用 | 全站零未定义变量（如 `var(--panel)`），正文/元信息可读性达标，`npm run build` 通过 | **Planned** |
| **T2：共享业务原语抽取** | 抽取 `OrganizationSwitcher`、`PageHeader`、`StatusBadge`、`GovernanceBanner`，消除各页面重复 JSX 与 `<style jsx>` 中的重复样式 | 8 个页面复用同一组织切换器与状态映射；无重复状态色定义 | **Planned** |
| **T3：SVG 图标替换 Unicode** | 用轻量 `1.5px` 线框 SVG 图标集替换 `workbench-shell.tsx` 中重复的 Unicode 字符（`☷`、`✳`、`⌘`） | 侧栏 12 个入口一路由一图标，macOS/Windows 渲染一致 | **Planned** |
| **T4：清理历史样式债务** | 重构 `auth-token-bar.tsx`（去除内联样式并支持已配置折叠态）；逐步将 `globals.css` 剩余页面规则迁移至模块化样式并清空废弃文件 | `globals.css` 不再承载单行压缩样式；内联 `style` 仅保留动态数据绑定 | **Planned** |

---

## 4. UI 变更开发与验收清单（Verification Checklist）

涉及 `apps/web/` 或 `desktop/macos/` 的 PR 在交付报告中应逐项核对，并**诚实区分“已实测”与“未运行”**：

### 4.1 自动化构建校验（必须运行）
- [ ] 在 `apps/web` 执行 `npm run build`（验证 TypeScript 类型与 Next.js 生产构建通过）。
- [ ] 若改动涉及 `apps/web/app/api/orgos/` 代理或认证链路，同步运行仓库 Python 边界测试（如 `pytest tests/test_architecture_boundaries.py`）。
- [ ] 若改动涉及 `desktop/macos/`，在 macOS 环境下运行 `swift test` 与对应构建检查。

### 4.2 视觉与交互核查清单（浏览器验收）
- [ ] **视口响应**：在 `1440px`（宽屏）、`1024px`（标准桌面）、`768px`（平板/窄窗口）和 `390px`（窄屏）下无横向溢出、文字截断错乱或按钮遮挡。
- [ ] **组织切换隔离**：连续切换两个不同组织，确认旧组织列表、详情与评估快照立即清空且不被慢响应回写。
- [ ] **治理与边界态**：检查加载态、正常空态、局部接口失败降级态、`401` 未认证提示、`403` 无权限提示、必填理由校验以及 `409` 并发冲突提示。
- [ ] **诚实展示核验**：检查截断提示（`is_complete=false`）、未计价（`未计价`）、非心跳提示（`AgentWorkStatus`）和 `unknown_outcome` 恢复边界是否清晰准确。
- [ ] **键盘与对比度**：纯键盘 `Tab` / `Enter` / `Space` 可遍历核心操作且焦点清晰可见；新增文本对比度满足 WCAG AA。
