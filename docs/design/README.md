# OrgOS Design System & Workbench UX Standards

Status: **Active baseline (v1.0.0) — target standard for all new and modified UI**  
Verified against repository baseline: `main` (`ef9aad6`, Workbench P3 / Capability Evolution baseline)  
Applies to: `apps/web/` (Next.js Workbench Console), `desktop/macos/` (SwiftUI Launcher), and visual product assets (`docs/assets/`)

本目录定义 OrgOS 项目的统一视觉语言、设计 Token、工作台组件与布局规范、AI 组织治理专属交互契约以及前端实现与验收标准。所有后续界面开发、页面重构与 AI 编码代理（Coding Agents）均需遵循本套规范，并与 [AGENTS.md](../../AGENTS.md) 及 [Engineering Standards v1](../engineering/engineering-standards-v1.md) 保持一致。

---

## 1. 规范文档导航

| 文档 | 核心内容 | 适用角色 |
|---|---|---|
| [design-system-v1.md](./design-system-v1.md) | 设计哲学、品牌美学、色彩与语义 Token、字号与排版、间距/栅格/圆角/阴影、图标与动效规范 | 设计师、前端、macOS、AI Agent |
| [components-and-layout.md](./components-and-layout.md) | 信息架构、侧栏与顶栏导航、5 类标准页面模板、核心基础与业务组件规范、状态徽章总表 | 前端、设计师、AI Agent |
| [orgos-governance-ux.md](./orgos-governance-ux.md) | OrgOS 领域专属 UX 契约：诚实展示、组织切换隔离、审批与并发冲突、异常恢复、能力进化边界、跨页深链、macOS 桌面端一致性 | 产品、前端、后端、macOS、AI Agent |
| [frontend-engineering-guidelines.md](./frontend-engineering-guidelines.md) | CSS 架构收敛规则、WCAG 2.1 AA 可访问性、存量债务增量迁移路线、浏览器验收清单 | 前端、QA、AI Agent |

---

## 2. 成熟度词汇与状态对齐

本目录沿用 [Engineering Standards v1](../engineering/engineering-standards-v1.md) 第 1 节的状态词汇，区分“设计目标”与“当前已落地实现”：

- **Implemented**：对应 Token、样式或交互模式已在代码中实现。
- **Enforced**：存在自动化检查（如 TypeScript 类型、Build、Lint、结构测试或 CI 门禁）防止违规合入。
- **Partial**：仅部分页面或路径已遵循，未覆盖区域明确列出。
- **Planned**：已确立为目标规范，尚未完成全量代码落地。
- **Deprecated**：历史遗留做法，禁止在新代码中继续使用。

> **重要原则**：规范文档的存在不代表存量页面已经全部迁移完成；任何对当前 UI 一致性或可访问性的声明都必须以实测结果为准。

---

## 3. 当前基线审计摘要（`main @ ef9aad6`）

通过对 `apps/web/` 与 `desktop/macos/` 的源码审计，当前界面体系的状态如下：

| 维度 | 当前状态 | 现状与主要债务 |
|---|---|---|
| 品牌视觉方向 | **Implemented (Partial)** | 已在 `workbench-ui.css` 建立浅色鼠尾草灰底（`#f5f7f4`）+ 纯白卡片（`#ffffff`）+ 深松绿品牌色（`#285c43`）的 Workbench 2.0 视觉基调。 |
| 样式架构 | **Partial / 需要收敛** | 存在 4 套并行样式来源：`workbench-ui.css`、`globals.css`（单行压缩历史样式）、4 个页面的 `<style jsx>`（`tasks` / `capabilities` / `planning` / `operations`）以及 `auth-token-bar.tsx` 的内联 `style={{...}}`。 |
| 色彩 Token | **Partial** | 仅定义了 10 余个基础变量；大量页面和历史 CSS 中散落硬编码色值（仅主绿色就存在 `#285c43`、`#315d45`、`#2f7654`、`#397b56`、`#2e5b3b`、`#426b4c`、`#315a3d` 等 7+ 种近似变体）。 |
| 字号与可读性 | **Partial（高优先整改）** | `workbench-ui.css` 与 `globals.css` 中大量正文、元信息与按钮使用 `8px–11px` 极小字号，且 `globals.css` 引用了未加载字体 `Manrope`；`operations` / `capabilities` 则为 `11px–14px`，整体不统一。 |
| 图标系统 | **Deprecated（Unicode 占位）** | `workbench-shell.tsx` 使用 Unicode 符号作为导航图标，且出现重复复用（`☷` 复用 3 次、`✳` 复用 2 次、`⌘` 复用），辨识度与跨平台渲染不一致。 |
| 布局容器宽度 | **Partial** | `workbench-ui.css` 使用 `1500px`，而 `operations` / `capabilities` 各自硬编码 `1180px`，切换页面时内容区域跳动。 |
| 治理与诚实展示交互 | **Implemented (Partial)** | 已具备多处优秀实践：`AgentWorkStatus` 明确标注“不代表实时运行心跳”、`operations` 支持截断提示（`is_complete=false`）、`capabilities` 与 `tasks` 已支持并发版本冲突与跨页 `returnTo` 上下文、组织切换清空脏数据。但尚未沉淀为所有页面强制复用的公共契约。 |
| macOS 启动器一致性 | **Partial** | `OrgOSLauncher`（SwiftUI）图标色为 `rgb(0.13, 0.30, 0.21)`（`#214D36`），略暗于 Web 主品牌色 `#285C43`；整体遵循原生 macOS 控件规范，需与 Web 端明确职责与视觉对齐标准。 |

---

## 4. 新开发与 PR 设计验收门槛

任何涉及 `apps/web/` 或 `desktop/macos/` 界面的变更，在提交 PR 前必须确认：

- [ ] 新增代码 **零硬编码色值**（统一使用 `--orgos-*` 语义 Token），禁止新增未加载字体或单行压缩 CSS。
- [ ] 正文与常规元信息字号符合可读性基线（正文 `13px–14px`，辅助/表格/元信息 `>= 12px`，禁止新增 `< 11px` 文本）。
- [ ] 状态徽章、风险等级、优先级文案与语义色严格遵守 [components-and-layout.md](./components-and-layout.md) 中的统一映射表。
- [ ] 组织切换清空旧组织状态并防止竞态覆盖（`requestSequence` / abort）。
- [ ] 审批、拒绝、归档、暂停、恢复等治理动作遵循 [orgos-governance-ux.md](./orgos-governance-ux.md)（展示权威边界、理由校验、`409` 并发冲突处理、不伪造分数或完整性）。
- [ ] 已执行 `apps/web` 的 `npm run build`（以及涉及 macOS 时的 `swift test` / build），并按 [frontend-engineering-guidelines.md](./frontend-engineering-guidelines.md) 诚实报告实际验证范围（区分构建验证与浏览器实测）。
