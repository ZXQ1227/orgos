/* OrgOS v2.1 Minimalist Workbench — Chinese-first i18n, Live SSE Streaming, Multi-Turn Follow-up, Full Markdown & Profiles */

const I18N = {
  zh: {
    brandSub: "自主 AI 公司操作系统",
    newMission: "+ 新建任务",
    missionsLabel: "任务列表",
    noMissions: "暂无任务，输入目标开始运行。",
    navOrg: "组织架构",
    navSkills: "技能库",
    navMemory: "演进记忆",
    navDeliverables: "交付物",
    navSettings: "设置与模型",
    readyTitle: "准备接收新的公司目标",
    stop: "停止",
    demoBadge: "本地演示 · 配置 API",
    evoOn: "自演化 ON",
    evoOff: "自演化 OFF",
    heroTitle: "给你的 AI 公司一个目标",
    heroDesc:
      "OrgOS 将一句目标自动拆解为多角色任务 DAG，执行受风险分级保护的工具闭环，产出真实可编辑文件至 <code>./deliverables/</code>，并在任务后自动沉淀可验证技能与演进记忆。",
    placeholderNew: "输入公司目标…（可用 {role:角色} 或 {skill:技能} 直接调用；Enter 发送，Shift+Enter 换行）",
    placeholderSteer: "任务正在执行中 — 输入补充指令即可实时注入纠偏（Enter 发送）…",
    placeholderFollowup: "继续在这个任务里追问、细化或要求修改交付物…（Enter 发送）",
    btnRun: "执行",
    btnSteer: "实时注入",
    btnFollowup: "继续迭代",
    statusMap: {
      idle: "空闲",
      planning: "规划中",
      executing: "执行中",
      synthesizing: "汇总中",
      evolving: "自演化中",
      completed: "已完成",
      failed: "失败",
      stopped: "已停止",
      pending: "待执行",
      in_progress: "进行中",
    },
    kindMap: {
      goal: "目标",
      followup: "追问迭代",
      steering: "本轮追加",
      plan: "CEO 规划",
      task_result: "专家交付",
      final_report: "执行总结",
      evolution: "能力自演化",
      error: "错误",
    },
    starters: [
      {
        title: "🚀 产品上线完整闭环",
        desc: "产品 + 工程 + QA 并行 DAG → 产出 3 份结构化交付物 + 自动沉淀技能",
        goal: "策划一个 AI 原生 SaaS 产品上线方案：完成定位简报、最小可行技术蓝图与上线质量验收。",
      },
      {
        title: "📈 动态招募新专家角色",
        desc: "CEO 自动识别能力缺口，动态创建新角色 .md 文件并委派执行",
        goal: "为我们的开发者工具制定增长与 SEO 获客策略，如缺少增长专家请动态招募并输出方案。",
      },
      {
        title: "🛡️ L0–L6 风险审批门禁",
        desc: "触发高风险 Shell 操作前自动挂起任务，展示内联审批卡等待一键放行",
        goal: "执行一次包含风险审批校验的工作区清理核查，并输出运维审计报告。",
      },
    ],
    copied: "已复制到剪贴板",
    saved: "已保存",
  },
  en: {
    brandSub: "Autonomous AI Company OS",
    newMission: "+ New Mission",
    missionsLabel: "Missions",
    noMissions: "No missions yet.",
    navOrg: "Organization",
    navSkills: "Skills",
    navMemory: "Memory",
    navDeliverables: "Deliverables",
    navSettings: "Settings",
    readyTitle: "Ready for a new company goal",
    stop: "Stop",
    demoBadge: "Local Demo · Configure API",
    evoOn: "Self-Evolution ON",
    evoOff: "Self-Evolution OFF",
    heroTitle: "Give your AI company a goal",
    heroDesc:
      "OrgOS turns one goal into a dynamic multi-role DAG, executes risk-governed tool loops, writes editable deliverables to <code>./deliverables/</code>, and distills verified skills &amp; evolution memory.",
    placeholderNew: "Describe a company goal… ({role:id} / {skill:name} supported; Enter to run)",
    placeholderSteer: "Mission running — type mid-turn steering update to inject live (Enter)…",
    placeholderFollowup: "Ask a follow-up or refine deliverables in this mission… (Enter to iterate)",
    btnRun: "Run",
    btnSteer: "Steer",
    btnFollowup: "Follow up",
    statusMap: {
      idle: "idle",
      planning: "planning",
      executing: "executing",
      synthesizing: "synthesizing",
      evolving: "evolving",
      completed: "completed",
      failed: "failed",
      stopped: "stopped",
      pending: "pending",
      in_progress: "running",
    },
    kindMap: {
      goal: "goal",
      followup: "follow-up",
      steering: "mid-turn",
      plan: "CEO plan",
      task_result: "specialist",
      final_report: "executive report",
      evolution: "evolution",
      error: "error",
    },
    starters: [
      {
        title: "🚀 Product Launch Closed Loop",
        desc: "Product + Engineering + QA DAG → 3 structured deliverables + evolved skill",
        goal: "Launch an AI-native SaaS product: define positioning, build a minimal technical blueprint, and verify launch readiness.",
      },
      {
        title: "📈 Dynamic Role Recruitment",
        desc: "CEO auto-recruits a new specialist .md role on disk and delegates work",
        goal: "Design a growth and SEO acquisition strategy for our developer tool, recruiting a specialist if needed.",
      },
      {
        title: "🛡️ L0–L6 Risk Approval Gate",
        desc: "Triggers a live inline human confirmation card before shell mutation",
        goal: "Run a workspace cleanup check with risk approval verification before finalizing our ops audit.",
      },
    ],
    copied: "Copied to clipboard",
    saved: "Saved",
  },
};

const state = {
  lang: "zh",
  bootstrap: null,
  activeMissionId: null,
  activeMission: null,
  tasks: [],
  messages: [],
  approvals: [],
  deliverables: [],
  liveTools: [],
  streaming: null, // { actor, kind, text }
  openDrawer: null,
  previewFile: null, // { path, content, editing }
};

const $ = (id) => document.getElementById(id);
const T = (key) => (I18N[state.lang] || I18N.zh)[key] || key;

function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 2200);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatInline(raw) {
  let s = escapeHtml(raw);
  // Clickable deliverable file links inside backticks or plain ./deliverables/...
  s = s.replace(/`(\.?\/?deliverables\/[^`\s]+)`/g, (_, p) => {
    const clean = p.replace(/^\.\//, "");
    return `<button type="button" class="file-link-btn" data-open-file="${clean}">📄 ./${clean}</button>`;
  });
  s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
  s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  return s;
}

function renderMarkdown(text) {
  const src = String(text ?? "").replace(/\r\n/g, "\n");
  // Extract fenced code blocks first
  const codeBlocks = [];
  const withPlaceholders = src.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
    const idx = codeBlocks.length;
    codeBlocks.push({ lang: lang || "text", code: code.replace(/\n$/, "") });
    return `\n@@CODEBLOCK_${idx}@@\n`;
  });

  const lines = withPlaceholders.split("\n");
  const out = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    const cbMatch = trimmed.match(/^@@CODEBLOCK_(\d+)@@$/);
    if (cbMatch) {
      const cb = codeBlocks[Number(cbMatch[1])];
      const b64 = btoa(unescape(encodeURIComponent(cb.code)));
      out.push(
        `<div class="code-block"><div class="code-head"><span>${escapeHtml(cb.lang)}</span><button type="button" class="copy-code-btn" data-copy-b64="${b64}">${state.lang === "zh" ? "复制" : "Copy"}</button></div><pre><code>${escapeHtml(cb.code)}</code></pre></div>`
      );
      i++;
      continue;
    }

    // Headings
    const hMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
    if (hMatch) {
      const lvl = hMatch[1].length;
      out.push(`<h${lvl}>${formatInline(hMatch[2])}</h${lvl}>`);
      i++;
      continue;
    }

    // Markdown Table
    if (trimmed.includes("|") && i + 1 < lines.length && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])) {
      const parseRow = (r) =>
        r
          .trim()
          .replace(/^\||\|$/g, "")
          .split("|")
          .map((c) => formatInline(c.trim()));
      const headers = parseRow(trimmed);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim().includes("|")) {
        rows.push(parseRow(lines[i]));
        i++;
      }
      out.push(
        `<table><thead><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows
          .map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`)
          .join("")}</tbody></table>`
      );
      continue;
    }

    // Blockquote
    if (trimmed.startsWith("> ")) {
      const qLines = [];
      while (i < lines.length && lines[i].trim().startsWith("> ")) {
        qLines.push(formatInline(lines[i].trim().slice(2)));
        i++;
      }
      out.push(`<blockquote>${qLines.join("<br/>")}</blockquote>`);
      continue;
    }

    // Unordered list (including checkboxes)
    if (/^[-*]\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
        let content = lines[i].trim().replace(/^[-*]\s+/, "");
        if (content.startsWith("[x] ") || content.startsWith("[X] ")) {
          content = "✅ " + content.slice(4);
        } else if (content.startsWith("[ ] ")) {
          content = "⬜ " + content.slice(4);
        }
        items.push(`<li>${formatInline(content)}</li>`);
        i++;
      }
      out.push(`<ul>${items.join("")}</ul>`);
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        const content = lines[i].trim().replace(/^\d+\.\s+/, "");
        items.push(`<li>${formatInline(content)}</li>`);
        i++;
      }
      out.push(`<ol>${items.join("")}</ol>`);
      continue;
    }

    // Paragraph
    const pLines = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,3}\s+|[-*]\s+|\d+\.\s+|> |@@CODEBLOCK_)/.test(lines[i].trim())
    ) {
      pLines.push(formatInline(lines[i].trim()));
      i++;
    }
    out.push(`<p>${pLines.join("<br/>")}</p>`);
  }

  return out.join("");
}

function bindInteractiveMarkdown(rootEl) {
  rootEl.querySelectorAll("[data-open-file]").forEach((btn) => {
    btn.onclick = () => openDeliverablePreview(btn.dataset.openFile);
  });
  rootEl.querySelectorAll("[data-copy-b64]").forEach((btn) => {
    btn.onclick = async () => {
      const raw = decodeURIComponent(escape(atob(btn.dataset.copyB64)));
      await navigator.clipboard.writeText(raw);
      showToast(T("copied"));
    };
  });
}

function isMissionActive(m) {
  return m && ["planning", "executing", "synthesizing", "evolving"].includes(m.status);
}

function applyStaticI18n() {
  document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.dataset.i18n;
    if (key === "heroDesc") {
      el.innerHTML = T(key);
    } else {
      el.textContent = T(key);
    }
  });
  $("langToggleBtn").textContent = state.lang === "zh" ? "EN" : "中";
  const grid = $("starterGrid");
  grid.innerHTML = T("starters")
    .map(
      (s) => `
      <button class="starter-card" data-goal="${escapeHtml(s.goal)}">
        <div class="starter-title">${escapeHtml(s.title)}</div>
        <div class="starter-desc">${escapeHtml(s.desc)}</div>
      </button>`
    )
    .join("");
  grid.querySelectorAll(".starter-card").forEach((card) => {
    card.onclick = () => submitGoal(card.dataset.goal);
  });
}

// -- Bootstrap & Rendering ---------------------------------------------------

async function refreshBootstrap() {
  state.bootstrap = await api("/api/bootstrap");
  const cfg = state.bootstrap.config;
  state.lang = cfg.language || "zh";
  document.documentElement.dataset.theme = cfg.theme || "auto";
  applyStaticI18n();

  $("companyName").textContent = cfg.company_name || "OrgOS";
  $("countRoles").textContent = state.bootstrap.roles.length;
  $("countSkills").textContent = state.bootstrap.skills.length;
  $("countMemory").textContent = state.bootstrap.memory.length;
  $("countDeliverables").textContent = state.bootstrap.deliverables.length;

  const wsFull = state.bootstrap.workspace || "";
  const wsParts = wsFull.split("/").filter(Boolean);
  $("workspacePathShort").textContent = wsParts.slice(-2).join("/") || wsFull;
  $("workspaceChip").title = wsFull;

  const mb = $("modeBadge");
  if (state.bootstrap.mode === "openai") {
    mb.textContent = `Live · ${cfg.model}`;
    mb.classList.add("live");
  } else {
    mb.textContent = T("demoBadge");
    mb.classList.remove("live");
  }
  $("evoBadge").textContent = cfg.self_evolution_mode ? T("evoOn") : T("evoOff");

  renderMissionList();
  renderQuickChips();
  renderActiveMission();
  if (state.openDrawer) renderDrawer(state.openDrawer);
}

function renderMissionList() {
  const list = $("missionList");
  const missions = state.bootstrap?.missions || [];
  if (!missions.length) {
    list.innerHTML = `<div style="padding:8px 10px;color:var(--muted);font-size:12px;">${escapeHtml(T("noMissions"))}</div>`;
    return;
  }
  list.innerHTML = missions
    .map(
      (m) => `
      <div class="mission-row">
        <button class="mission-item ${m.mission_id === state.activeMissionId ? "active" : ""}" data-mid="${m.mission_id}">
          <span class="mission-dot ${m.status}"></span>
          <span class="mission-item-title">${escapeHtml(m.title)}</span>
        </button>
        <button class="mission-del" data-del-mid="${m.mission_id}" title="Delete">✕</button>
      </div>`
    )
    .join("");

  list.querySelectorAll(".mission-item").forEach((btn) => {
    btn.onclick = () => selectMission(btn.dataset.mid);
  });
  list.querySelectorAll(".mission-del").forEach((btn) => {
    btn.onclick = async (e) => {
      e.stopPropagation();
      const mid = btn.dataset.delMid;
      await api(`/api/missions/${mid}`, { method: "DELETE" });
      if (state.activeMissionId === mid) {
        state.activeMissionId = null;
        state.activeMission = null;
        state.tasks = [];
        state.messages = [];
        state.approvals = [];
        state.deliverables = [];
      }
      await refreshBootstrap();
    };
  });
}

function renderQuickChips() {
  const wrap = $("quickChips");
  const roles = (state.bootstrap?.roles || []).filter((r) => r.enabled && r.id !== "ceo").slice(0, 4);
  const skills = (state.bootstrap?.skills || []).filter((s) => s.enabled).slice(0, 3);
  const chips = [
    ...roles.map((r) => `{role:${r.id}}`),
    ...skills.map((s) => `{skill:${s.name}}`),
  ];
  wrap.innerHTML = chips
    .map((c) => `<button type="button" class="chip" data-insert="${escapeHtml(c)}">${escapeHtml(c)}</button>`)
    .join("");
  wrap.querySelectorAll(".chip").forEach((btn) => {
    btn.onclick = () => {
      const inp = $("goalInput");
      inp.value = (inp.value ? inp.value + " " : "") + btn.dataset.insert + " ";
      inp.focus();
    };
  });
}

async function selectMission(missionId) {
  state.activeMissionId = missionId;
  state.liveTools = [];
  const data = await api(`/api/missions/${missionId}`);
  state.activeMission = data.mission;
  state.tasks = data.tasks;
  state.messages = data.messages;
  state.approvals = data.approvals;
  state.deliverables = data.deliverables;
  if (!isMissionActive(state.activeMission)) {
    state.streaming = null;
  }
  renderMissionList();
  renderActiveMission();
}

function renderActiveMission() {
  const m = state.activeMission;
  const empty = $("emptyState");
  const msgsEl = $("messages");
  const dag = $("dagStrip");
  const composer = $("composerForm");
  const input = $("goalInput");
  const sendBtn = $("sendBtn");
  const stopBtn = $("stopMissionBtn");
  const statusMap = T("statusMap");
  const kindMap = T("kindMap");

  if (!m) {
    $("activeMissionTitle").textContent = T("readyTitle");
    const sb = $("activeMissionStatus");
    sb.textContent = statusMap.idle;
    sb.className = "status-badge";
    empty.classList.remove("hidden");
    msgsEl.innerHTML = "";
    dag.classList.add("hidden");
    stopBtn.classList.add("hidden");
    composer.classList.remove("steering-mode", "followup-mode");
    input.placeholder = T("placeholderNew");
    sendBtn.textContent = T("btnRun");
    return;
  }

  empty.classList.add("hidden");
  $("activeMissionTitle").textContent = m.title;
  const sb = $("activeMissionStatus");
  sb.textContent = statusMap[m.status] || m.status;
  sb.className = `status-badge ${m.status}`;

  const active = isMissionActive(m);
  stopBtn.classList.toggle("hidden", !active);
  composer.classList.toggle("steering-mode", active);
  composer.classList.toggle("followup-mode", !active);
  if (active) {
    input.placeholder = T("placeholderSteer");
    sendBtn.textContent = T("btnSteer");
  } else {
    input.placeholder = T("placeholderFollowup");
    sendBtn.textContent = T("btnFollowup");
  }

  // DAG Strip
  if (state.tasks.length) {
    dag.classList.remove("hidden");
    dag.innerHTML = state.tasks
      .map(
        (t) => `
        <div class="dag-node ${t.status}">
          <span class="mission-dot ${t.status}"></span>
          <strong>${escapeHtml(t.role_id)}</strong>
          <span>${escapeHtml(t.title)}</span>
          <span style="color:var(--muted)">(${escapeHtml(statusMap[t.status] || t.status)})</span>
        </div>`
      )
      .join("");
  } else {
    dag.classList.add("hidden");
  }

  const blocks = [];
  for (const msg of state.messages) {
    if (msg.kind === "approval_request") continue;
    const cls = [
      "msg-card",
      msg.role === "user" ? "user" : "",
      msg.kind === "followup" ? "followup" : "",
      msg.kind === "steering" ? "steering" : "",
      msg.kind === "evolution" ? "evolution" : "",
      msg.kind === "error" ? "error" : "",
    ].join(" ");
    blocks.push(`
      <div class="${cls}">
        <div class="msg-meta">
          <span class="msg-actor">${escapeHtml(msg.actor || msg.role)}</span>
          <span>${escapeHtml(kindMap[msg.kind] || msg.kind)}</span>
        </div>
        <div class="md-body">${renderMarkdown(msg.content)}</div>
      </div>
    `);
  }

  // Live Streaming Bubble
  if (state.streaming && state.streaming.text) {
    blocks.push(`
      <div class="msg-card streaming" id="streamingCard">
        <div class="msg-meta">
          <span class="msg-actor">${escapeHtml(state.streaming.actor)}</span>
          <span>${state.lang === "zh" ? "实时生成中…" : "streaming…"}</span>
        </div>
        <div class="md-body">${renderMarkdown(state.streaming.text)}<span class="cursor-blink"></span></div>
      </div>
    `);
  }

  // Live Tool Activity Pills
  if (active && state.liveTools.length) {
    blocks.push(`
      <div class="msg-card">
        <div class="msg-meta"><span class="msg-actor">${state.lang === "zh" ? "实时工具执行" : "Live Tools"}</span></div>
        <div class="tool-pills">
          ${state.liveTools
            .slice(-8)
            .map((t) => `<span class="tool-pill">${escapeHtml(t.actor)} → ${escapeHtml(t.tool)} [${t.status}]</span>`)
            .join("")}
        </div>
      </div>
    `);
  }

  // Inline Risk Approval Cards
  for (const apr of state.approvals) {
    const pending = apr.status === "pending";
    blocks.push(`
      <div class="approval-card ${pending ? "" : "resolved"}">
        <div class="approval-head">
          <span class="risk-tag">${escapeHtml(apr.risk_level)} · ${apr.risk_score}/100</span>
          <span>${escapeHtml(apr.actor)} → <code>${escapeHtml(apr.tool_name)}</code></span>
          <span style="margin-left:auto;font-size:12px;color:var(--muted)">${escapeHtml(apr.status)}</span>
        </div>
        <div style="font-size:12px;color:var(--muted)">${escapeHtml(apr.risk_report?.reason || "")}</div>
        <div class="approval-cmd">${escapeHtml(apr.action_summary)}</div>
        ${
          pending
            ? `<div class="approval-actions">
                 <button class="btn btn-ok btn-sm" data-apr="${apr.approval_id}" data-ok="1">${state.lang === "zh" ? "批准并执行" : "Approve & Execute"}</button>
                 <button class="btn btn-danger btn-sm" data-apr="${apr.approval_id}" data-ok="0">${state.lang === "zh" ? "拒绝" : "Reject"}</button>
               </div>`
            : ""
        }
      </div>
    `);
  }

  // Clickable Deliverables strip
  if (state.deliverables.length) {
    blocks.push(`
      <div class="msg-card">
        <div class="msg-meta">
          <span class="msg-actor">${state.lang === "zh" ? "本任务交付物" : "Deliverables"}</span>
          <span>${state.deliverables.length} ${state.lang === "zh" ? "份文件" : "file(s)"}</span>
        </div>
        <div class="tool-pills">
          ${state.deliverables
            .map(
              (d) =>
                `<button type="button" class="file-link-btn" data-open-file="${escapeHtml(d.rel_path)}">📄 ${escapeHtml(d.rel_path)}</button>`
            )
            .join("")}
        </div>
      </div>
    `);
  }

  msgsEl.innerHTML = blocks.join("");
  bindInteractiveMarkdown(msgsEl);

  msgsEl.querySelectorAll("[data-apr]").forEach((btn) => {
    btn.onclick = async () => {
      await api(`/api/approvals/${btn.dataset.apr}`, {
        method: "POST",
        body: JSON.stringify({ approved: btn.dataset.ok === "1" }),
      });
      await selectMission(state.activeMissionId);
    };
  });

  const stream = $("stream");
  stream.scrollTop = stream.scrollHeight;
}

// -- Drawers -----------------------------------------------------------------

function openDrawer(kind) {
  state.openDrawer = kind;
  $("drawerBackdrop").classList.remove("hidden");
  $("drawer").classList.remove("hidden");
  renderDrawer(kind);
}

function closeDrawer() {
  state.openDrawer = null;
  state.previewFile = null;
  $("drawerBackdrop").classList.add("hidden");
  $("drawer").classList.add("hidden");
}

async function openDeliverablePreview(relPath) {
  const data = await api(`/api/deliverables/read?path=${encodeURIComponent(relPath)}`);
  state.previewFile = { ...data, editing: false };
  openDrawer("deliverables");
}

function renderDrawer(kind) {
  const body = $("drawerBody");
  const title = $("drawerTitle");
  const b = state.bootstrap;
  if (!b) return;
  const zh = state.lang === "zh";

  if (kind === "org") {
    title.textContent = zh ? "组织架构与角色 (org/roles/*.md)" : "Organization & Roles (org/roles/*.md)";
    body.innerHTML = `
      <div class="panel-card">
        <div class="panel-row"><strong>${zh ? "公司章程 (company.md)" : "Company Charter (company.md)"}</strong><button class="btn btn-sm btn-primary" id="saveCompanyBtn">${zh ? "保存章程" : "Save"}</button></div>
        <div class="field"><textarea id="companyMdInput">${escapeHtml(b.company_md)}</textarea></div>
      </div>
      <div class="panel-card">
        <strong>${zh ? "手动招募新专家角色" : "Recruit New Specialist Role"}</strong>
        <div class="field"><label>ID (slug)</label><input id="newRoleId" placeholder="e.g. growth-lead" /></div>
        <div class="field"><label>${zh ? "名称" : "Name"}</label><input id="newRoleName" placeholder="${zh ? "增长负责人" : "Growth Lead"}" /></div>
        <div class="field"><label>${zh ? "部门" : "Department"}</label><input id="newRoleDept" value="Specialists" /></div>
        <div class="field"><label>${zh ? "职责说明" : "Description"}</label><input id="newRoleDesc" /></div>
        <div class="field"><label>System Prompt</label><textarea id="newRolePrompt"></textarea></div>
        <button class="btn btn-primary btn-sm" id="addRoleBtn">${zh ? "创建角色 (.md)" : "Create Role (.md)"}</button>
      </div>
      ${b.roles
        .map(
          (r) => `
          <div class="panel-card">
            <div class="panel-row">
              <strong>${escapeHtml(r.emoji)} ${escapeHtml(r.name)} <code>${escapeHtml(r.id)}</code></strong>
              <span style="font-size:11px;color:var(--muted)">${escapeHtml(r.department)}</span>
            </div>
            <div style="font-size:12px;color:var(--muted)">${escapeHtml(r.description)}</div>
            <div class="panel-row">
              <span style="font-size:11px;font-family:var(--mono);color:var(--muted)">./${escapeHtml(r.file_path)}</span>
              ${r.builtin ? "" : `<button class="btn btn-sm btn-danger" data-del-role="${escapeHtml(r.id)}">${zh ? "删除" : "Delete"}</button>`}
            </div>
          </div>`
        )
        .join("")}
    `;
    $("saveCompanyBtn").onclick = async () => {
      await api("/api/company", { method: "PUT", body: JSON.stringify({ content: $("companyMdInput").value }) });
      showToast(T("saved"));
      await refreshBootstrap();
    };
    $("addRoleBtn").onclick = async () => {
      await api("/api/roles", {
        method: "POST",
        body: JSON.stringify({
          id: $("newRoleId").value,
          name: $("newRoleName").value,
          department: $("newRoleDept").value,
          description: $("newRoleDesc").value,
          system_prompt: $("newRolePrompt").value,
        }),
      });
      showToast(T("saved"));
      await refreshBootstrap();
    };
    body.querySelectorAll("[data-del-role]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/roles/${btn.dataset.delRole}`, { method: "DELETE" });
        await refreshBootstrap();
      };
    });
    return;
  }

  if (kind === "skills") {
    title.textContent = zh ? "自演化技能库 (skills/*/skill.md)" : "Self-Evolving Skills (skills/*/skill.md)";
    body.innerHTML = `
      <div class="panel-card">
        <strong>${zh ? "新建技能" : "Author New Skill"}</strong>
        <div class="field"><label>${zh ? "名称 (slug)" : "Name (slug)"}</label><input id="newSkillName" placeholder="e.g. api-audit" /></div>
        <div class="field"><label>${zh ? "触发描述" : "Trigger Description"}</label><input id="newSkillDesc" placeholder="${zh ? "说明何时自动加载该技能" : "When to load this skill"}" /></div>
        <div class="field"><label>${zh ? "执行指令 (Markdown)" : "Instructions (Markdown)"}</label><textarea id="newSkillBody" placeholder="# 步骤&#10;1. ..."></textarea></div>
        <button class="btn btn-primary btn-sm" id="addSkillBtn">${zh ? "保存技能" : "Save Skill"}</button>
      </div>
      ${b.skills
        .map(
          (s) => `
          <div class="panel-card">
            <div class="panel-row">
              <strong>🧬 ${escapeHtml(s.name)} <span style="color:var(--muted)">v${s.version}</span></strong>
              <span class="status-badge ${s.verified ? "completed" : ""}">${s.verified ? (zh ? "已验证" : "verified") : (zh ? "草稿" : "draft")}</span>
            </div>
            <div style="font-size:12px;color:var(--muted)">${escapeHtml(s.description)}</div>
            <div class="panel-row">
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                ${s.verified ? "" : `<button class="btn btn-sm btn-ok" data-verify-skill="${escapeHtml(s.name)}">${zh ? "验证通过" : "Verify"}</button>`}
                ${(s.backups || [])
                  .slice(-2)
                  .map(
                    (bk) =>
                      `<button class="btn btn-sm" data-rb-skill="${escapeHtml(s.name)}" data-rb-file="${escapeHtml(bk)}">${zh ? "回滚" : "Rollback"} ${escapeHtml(bk)}</button>`
                  )
                  .join("")}
              </div>
              <button class="btn btn-sm btn-danger" data-del-skill="${escapeHtml(s.name)}">${zh ? "删除" : "Delete"}</button>
            </div>
          </div>`
        )
        .join("")}
    `;
    $("addSkillBtn").onclick = async () => {
      await api("/api/skills", {
        method: "POST",
        body: JSON.stringify({
          name: $("newSkillName").value,
          description: $("newSkillDesc").value,
          instructions: $("newSkillBody").value,
        }),
      });
      showToast(T("saved"));
      await refreshBootstrap();
    };
    body.querySelectorAll("[data-verify-skill]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/skills/${btn.dataset.verifySkill}/verify`, { method: "POST", body: "{}" });
        await refreshBootstrap();
      };
    });
    body.querySelectorAll("[data-rb-skill]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/skills/${btn.dataset.rbSkill}/rollback`, {
          method: "POST",
          body: JSON.stringify({ backup: btn.dataset.rbFile }),
        });
        await refreshBootstrap();
      };
    });
    body.querySelectorAll("[data-del-skill]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/skills/${btn.dataset.delSkill}`, { method: "DELETE" });
        await refreshBootstrap();
      };
    });
    return;
  }

  if (kind === "memory") {
    title.textContent = zh ? "组织与演进记忆" : "Evolution & Company Memory";
    body.innerHTML = `
      <div class="panel-card">
        <strong>${zh ? "添加已验证记忆" : "Add Verified Memory Fact"}</strong>
        <div class="field"><label>${zh ? "作用域" : "Scope"}</label>
          <select id="newMemScope">
            <option value="evolution">evolution (${zh ? "每次任务自动注入" : "auto-injected every mission"})</option>
            <option value="company">company (${zh ? "公司级规范" : "company-wide"})</option>
            <option value="project">project (${zh ? "项目级上下文" : "project context"})</option>
          </select>
        </div>
        <div class="field"><label>Key</label><input id="newMemKey" placeholder="e.g. python-runtime" /></div>
        <div class="field"><label>${zh ? "内容" : "Verified Fact"}</label><textarea id="newMemContent"></textarea></div>
        <button class="btn btn-primary btn-sm" id="addMemBtn">${zh ? "保存记忆" : "Save Fact"}</button>
      </div>
      ${
        b.memory.length
          ? b.memory
              .map(
                (e) => `
              <div class="panel-card">
                <div class="panel-row">
                  <strong>[${escapeHtml(e.scope)}] ${escapeHtml(e.key)}</strong>
                  <button class="btn btn-sm btn-danger" data-del-mem-scope="${escapeHtml(e.scope)}" data-del-mem-key="${escapeHtml(e.key)}">${zh ? "删除" : "Delete"}</button>
                </div>
                <div style="font-size:12px;white-space:pre-wrap">${escapeHtml(e.content)}</div>
              </div>`
              )
              .join("")
          : `<div style="color:var(--muted);font-size:13px">${zh ? "暂无记忆条目。开启自演化并完成一次任务后将自动沉淀已验证事实。" : "No memory entries yet."}</div>`
      }
    `;
    $("addMemBtn").onclick = async () => {
      await api("/api/memory", {
        method: "POST",
        body: JSON.stringify({
          scope: $("newMemScope").value,
          key: $("newMemKey").value,
          content: $("newMemContent").value,
        }),
      });
      showToast(T("saved"));
      await refreshBootstrap();
    };
    body.querySelectorAll("[data-del-mem-key]").forEach((btn) => {
      btn.onclick = async () => {
        await api(
          `/api/memory?scope=${encodeURIComponent(btn.dataset.delMemScope)}&key=${encodeURIComponent(btn.dataset.delMemKey)}`,
          { method: "DELETE" }
        );
        await refreshBootstrap();
      };
    });
    return;
  }

  if (kind === "deliverables") {
    title.textContent = zh ? "工作区交付物" : "Workspace Deliverables";
    const pf = state.previewFile;
    let previewHtml = "";
    if (pf) {
      previewHtml = `
        <div class="panel-card">
          <div class="panel-row">
            <strong style="font-family:var(--mono);font-size:12px">📄 ${escapeHtml(pf.path)}</strong>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              <button class="btn btn-sm" id="toggleEditDelivBtn">${pf.editing ? (zh ? "预览" : "Preview") : (zh ? "编辑" : "Edit")}</button>
              ${pf.editing ? `<button class="btn btn-sm btn-primary" id="saveDelivBtn">${zh ? "保存" : "Save"}</button>` : ""}
              <button class="btn btn-sm" id="copyDelivBtn">${zh ? "复制" : "Copy"}</button>
              <button class="btn btn-sm" id="revealDelivBtn">${zh ? "Finder 打开" : "Reveal"}</button>
              <button class="btn btn-sm" id="clearPreviewBtn">${zh ? "关闭" : "Close"}</button>
            </div>
          </div>
          ${
            pf.editing
              ? `<textarea class="file-editor" id="delivEditor">${escapeHtml(pf.content)}</textarea>`
              : `<div class="file-preview md-body" id="delivRendered">${renderMarkdown(pf.content)}</div>`
          }
        </div>`;
    }

    body.innerHTML =
      previewHtml +
      (b.deliverables.length
        ? b.deliverables
            .map(
              (d) => `
            <div class="panel-card">
              <div class="panel-row">
                <strong style="font-family:var(--mono);font-size:12px">${escapeHtml(d.rel_path)}</strong>
                <div style="display:flex;gap:6px">
                  <button class="btn btn-sm" data-read-deliv="${escapeHtml(d.rel_path)}">${zh ? "查看 / 编辑" : "Inspect"}</button>
                  <button class="btn btn-sm" data-reveal-deliv="${escapeHtml(d.rel_path)}">Finder</button>
                </div>
              </div>
              <div style="font-size:12px;color:var(--muted)">${zh ? "角色" : "Role"}: ${escapeHtml(d.role_id)} · ${escapeHtml(d.summary)}</div>
            </div>`
            )
            .join("")
        : `<div style="color:var(--muted)">${zh ? "还没有生成交付物。" : "No deliverables generated yet."}</div>`);

    if (pf) {
      const rend = $("delivRendered");
      if (rend) bindInteractiveMarkdown(rend);
      $("toggleEditDelivBtn").onclick = () => {
        state.previewFile.editing = !state.previewFile.editing;
        renderDrawer("deliverables");
      };
      if ($("saveDelivBtn")) {
        $("saveDelivBtn").onclick = async () => {
          const newContent = $("delivEditor").value;
          await api("/api/deliverables/write", {
            method: "PUT",
            body: JSON.stringify({ path: pf.path, content: newContent }),
          });
          state.previewFile.content = newContent;
          state.previewFile.editing = false;
          showToast(T("saved"));
          renderDrawer("deliverables");
        };
      }
      $("copyDelivBtn").onclick = async () => {
        await navigator.clipboard.writeText(pf.content);
        showToast(T("copied"));
      };
      $("revealDelivBtn").onclick = async () => {
        await api("/api/workspace/reveal", { method: "POST", body: JSON.stringify({ path: pf.path }) });
      };
      $("clearPreviewBtn").onclick = () => {
        state.previewFile = null;
        renderDrawer("deliverables");
      };
    }
    body.querySelectorAll("[data-read-deliv]").forEach((btn) => {
      btn.onclick = () => openDeliverablePreview(btn.dataset.readDeliv);
    });
    body.querySelectorAll("[data-reveal-deliv]").forEach((btn) => {
      btn.onclick = async () => {
        await api("/api/workspace/reveal", { method: "POST", body: JSON.stringify({ path: btn.dataset.revealDeliv }) });
      };
    });
    return;
  }

  if (kind === "settings") {
    title.textContent = zh ? "设置、模型方案与工作区" : "Settings, Profiles & Workspace";
    const cfg = b.config;
    const profiles = cfg.profiles || [];

    body.innerHTML = `
      <div class="panel-card">
        <strong>📁 ${zh ? "当前工作区目录（可绑定任意本地项目）" : "Workspace Directory"}</strong>
        <div class="field"><input id="cfgWorkspacePath" value="${escapeHtml(b.workspace)}" style="font-family:var(--mono);font-size:12px" /></div>
        <div class="panel-row">
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            <button class="btn btn-sm btn-primary" id="switchWsBtn">${zh ? "切换工作区" : "Switch"}</button>
            <button class="btn btn-sm" id="pickWsBtn">${zh ? "选择文件夹…" : "Choose Folder…"}</button>
            <button class="btn btn-sm" id="revealWsBtn">${zh ? "在 Finder 打开" : "Open in Finder"}</button>
          </div>
        </div>
      </div>

      <div class="panel-card">
        <strong>🔌 ${zh ? "OpenAI 兼容大模型配置" : "OpenAI-Compatible LLM Provider"}</strong>
        <div class="field"><label>API Base URL</label><input id="cfgBaseUrl" value="${escapeHtml(cfg.api_base_url)}" /></div>
        <div class="field"><label>API Key ${cfg.has_api_key ? `(${escapeHtml(cfg.api_key_masked)})` : (zh ? "（留空 = 本地演示模式）" : "(empty = Local Demo)")}</label><input id="cfgApiKey" type="password" placeholder="${zh ? "留空保持当前，或粘贴新 API Key" : "Leave blank to keep current"}" /></div>
        <div class="field"><label>${zh ? "模型名称" : "Model"}</label><input id="cfgModel" list="modelCatalogList" value="${escapeHtml(cfg.model)}" />
          <datalist id="modelCatalogList">${(cfg.model_catalog || []).map((m) => `<option value="${escapeHtml(m)}"></option>`).join("")}</datalist>
        </div>
        <div class="panel-row">
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            <button class="btn btn-sm" id="testConnBtn">${zh ? "测试连接" : "Test Connection"}</button>
            <button class="btn btn-sm" id="fetchModelsBtn">${zh ? "拉取模型列表" : "Fetch Models"}</button>
          </div>
        </div>
        <div id="connTestOutput" class="hidden"></div>
      </div>

      <div class="panel-card">
        <strong>⭐ ${zh ? "多模型方案（一键切换）" : "Saved Profiles"}</strong>
        <div class="panel-row">
          <input id="newProfileName" placeholder="${zh ? "方案名称（如 DeepSeek / OpenAI / Ollama）" : "Profile name"}" style="flex:1;padding:7px 10px;border-radius:8px;border:1px solid var(--border);background:var(--surface);color:var(--text)" />
          <button class="btn btn-sm" id="saveProfileBtn">${zh ? "保存当前为方案" : "Save Current"}</button>
        </div>
        ${
          profiles.length
            ? profiles
                .map(
                  (p) => `
                  <div class="panel-row" style="padding:6px 8px;border:1px solid var(--border);border-radius:8px;background:var(--surface)">
                    <div style="min-width:0">
                      <strong>${escapeHtml(p.name)}</strong> ${p.id === cfg.active_profile_id ? '<span class="status-badge completed">active</span>' : ""}
                      <div style="font-size:11px;color:var(--muted);font-family:var(--mono)">${escapeHtml(p.model)} · ${escapeHtml(p.api_base_url)}</div>
                    </div>
                    <div style="display:flex;gap:6px">
                      <button class="btn btn-sm btn-primary" data-apply-prof="${escapeHtml(p.id)}">${zh ? "切换" : "Use"}</button>
                      <button class="btn btn-sm btn-danger" data-del-prof="${escapeHtml(p.id)}">${zh ? "删" : "×"}</button>
                    </div>
                  </div>`
                )
                .join("")
            : `<div style="font-size:12px;color:var(--muted)">${zh ? "暂无保存方案，填入上方模型参数后可一键保存。" : "No saved profiles yet."}</div>`
        }
      </div>

      <div class="panel-card">
        <strong>🏢 ${zh ? "公司自治与外观" : "Autonomy & Appearance"}</strong>
        <div class="field"><label>${zh ? "公司名称" : "Company Name"}</label><input id="cfgCompanyName" value="${escapeHtml(cfg.company_name)}" /></div>
        <div class="field"><label>${zh ? "执行模式" : "Execution Mode"}</label>
          <select id="cfgExecMode">
            <option value="parallel" ${cfg.execution_mode === "parallel" ? "selected" : ""}>${zh ? "并行 DAG" : "Parallel DAG"}</option>
            <option value="sequential" ${cfg.execution_mode === "sequential" ? "selected" : ""}>${zh ? "串行顺序" : "Sequential"}</option>
          </select>
        </div>
        <div class="toggle-row">
          <div><strong>${zh ? "自演化模式 (Self-Evolution)" : "Self-Evolution Mode"}</strong><div style="font-size:11px;color:var(--muted)">${zh ? "任务后自动沉淀演进记忆与可验证技能（自动 .bak 备份）" : "Auto-distill verified facts & evolve skills"}</div></div>
          <input type="checkbox" id="cfgSelfEvo" ${cfg.self_evolution_mode ? "checked" : ""} />
        </div>
        <div class="toggle-row">
          <div><strong>${zh ? "动态招募专家角色" : "Auto-Recruit Specialist Roles"}</strong><div style="font-size:11px;color:var(--muted)">${zh ? "允许 CEO 按需创建 org/roles/*.md 新专家" : "Let CEO create new org/roles/*.md specialists"}</div></div>
          <input type="checkbox" id="cfgAutoRecruit" ${cfg.auto_recruit_roles ? "checked" : ""} />
        </div>
        <div class="panel-row">
          <div class="field" style="flex:1"><label>${zh ? "界面语言" : "Language"}</label>
            <select id="cfgLang">
              <option value="zh" ${cfg.language !== "en" ? "selected" : ""}>简体中文</option>
              <option value="en" ${cfg.language === "en" ? "selected" : ""}>English</option>
            </select>
          </div>
          <div class="field" style="flex:1"><label>${zh ? "主题" : "Theme"}</label>
            <select id="cfgTheme">
              <option value="auto" ${cfg.theme === "auto" ? "selected" : ""}>${zh ? "跟随系统" : "Auto"}</option>
              <option value="light" ${cfg.theme === "light" ? "selected" : ""}>${zh ? "浅色" : "Light"}</option>
              <option value="dark" ${cfg.theme === "dark" ? "selected" : ""}>${zh ? "深色" : "Dark"}</option>
            </select>
          </div>
        </div>
        <button class="btn btn-primary" id="saveSettingsBtn">${zh ? "保存设置" : "Save Settings"}</button>
      </div>
    `;

    $("switchWsBtn").onclick = async () => {
      const p = $("cfgWorkspacePath").value.trim();
      if (!p) return;
      try {
        await api("/api/workspace/switch", { method: "POST", body: JSON.stringify({ path: p }) });
        state.activeMissionId = null;
        state.activeMission = null;
        showToast(zh ? "已切换工作区" : "Workspace switched");
        await refreshBootstrap();
      } catch (e) {
        showToast(e.message);
      }
    };
    $("pickWsBtn").onclick = async () => {
      try {
        const res = await api("/api/workspace/pick", { method: "POST", body: "{}" });
        if (!res.cancelled) {
          state.activeMissionId = null;
          state.activeMission = null;
          showToast(zh ? "已切换工作区" : "Workspace switched");
          await refreshBootstrap();
        }
      } catch (e) {
        showToast(e.message);
      }
    };
    $("revealWsBtn").onclick = async () => {
      await api("/api/workspace/reveal", { method: "POST", body: JSON.stringify({ path: "." }) });
    };

    $("testConnBtn").onclick = async () => {
      const out = $("connTestOutput");
      out.className = "test-result";
      out.textContent = zh ? "正在测试连接…" : "Testing connection…";
      out.classList.remove("hidden");
      try {
        const res = await api("/api/config/test", {
          method: "POST",
          body: JSON.stringify({
            api_base_url: $("cfgBaseUrl").value.trim(),
            api_key: $("cfgApiKey").value.trim() || undefined,
            model: $("cfgModel").value.trim(),
          }),
        });
        out.className = `test-result ${res.ok ? "ok" : "err"}`;
        out.textContent = res.message;
      } catch (e) {
        out.className = "test-result err";
        out.textContent = e.message;
      }
    };

    $("fetchModelsBtn").onclick = async () => {
      const out = $("connTestOutput");
      out.className = "test-result";
      out.textContent = zh ? "正在拉取模型列表…" : "Fetching models…";
      out.classList.remove("hidden");
      try {
        const res = await api("/api/config/fetch-models", {
          method: "POST",
          body: JSON.stringify({
            api_base_url: $("cfgBaseUrl").value.trim(),
            api_key: $("cfgApiKey").value.trim() || undefined,
          }),
        });
        out.className = "test-result ok";
        out.textContent = zh ? `已获取 ${res.models.length} 个模型（可在模型输入框下拉选择）` : `Found ${res.models.length} models`;
        if (res.models.length && !$("cfgModel").value.trim()) $("cfgModel").value = res.models[0];
        await refreshBootstrap();
      } catch (e) {
        out.className = "test-result err";
        out.textContent = e.message;
      }
    };

    $("saveProfileBtn").onclick = async () => {
      const name = $("newProfileName").value.trim() || $("cfgModel").value.trim();
      await api("/api/profiles", {
        method: "POST",
        body: JSON.stringify({
          name,
          api_base_url: $("cfgBaseUrl").value.trim(),
          api_key: $("cfgApiKey").value.trim() || undefined,
          model: $("cfgModel").value.trim(),
        }),
      });
      showToast(T("saved"));
      await refreshBootstrap();
    };

    body.querySelectorAll("[data-apply-prof]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/profiles/${btn.dataset.applyProf}/apply`, { method: "POST", body: "{}" });
        showToast(zh ? "已切换模型方案" : "Profile applied");
        await refreshBootstrap();
      };
    });
    body.querySelectorAll("[data-del-prof]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/profiles/${btn.dataset.delProf}`, { method: "DELETE" });
        await refreshBootstrap();
      };
    });

    $("saveSettingsBtn").onclick = async () => {
      const payload = {
        api_base_url: $("cfgBaseUrl").value.trim(),
        model: $("cfgModel").value.trim(),
        company_name: $("cfgCompanyName").value.trim() || "OrgOS",
        execution_mode: $("cfgExecMode").value,
        self_evolution_mode: $("cfgSelfEvo").checked,
        auto_recruit_roles: $("cfgAutoRecruit").checked,
        language: $("cfgLang").value,
        theme: $("cfgTheme").value,
      };
      const newKey = $("cfgApiKey").value.trim();
      if (newKey) payload.api_key = newKey;
      await api("/api/config", { method: "PUT", body: JSON.stringify(payload) });
      showToast(T("saved"));
      await refreshBootstrap();
      closeDrawer();
    };
  }
}

// -- Live SSE Stream ---------------------------------------------------------

function connectSSE() {
  const es = new EventSource("/api/events");
  const reloadIfCurrent = async (data) => {
    await refreshBootstrap();
    const targetMid = data?.mission_id || data?.mission?.mission_id;
    if (targetMid && targetMid === state.activeMissionId) {
      await selectMission(state.activeMissionId);
    }
  };

  for (const ev of [
    "mission_created",
    "mission_updated",
    "plan_created",
    "task_updated",
    "message",
    "approval_required",
    "approval_resolved",
    "steering_injected",
    "role_recruited",
    "evolution_completed",
    "mission_done",
    "mission_error",
    "workspace_switched",
  ]) {
    es.addEventListener(ev, (e) => {
      try {
        reloadIfCurrent(JSON.parse(e.data));
      } catch {}
    });
  }

  es.addEventListener("stream_token", (e) => {
    try {
      const d = JSON.parse(e.data);
      if (d.mission_id !== state.activeMissionId) return;
      if (d.reset || !state.streaming || state.streaming.actor !== d.actor) {
        state.streaming = { actor: d.actor, kind: d.kind, text: d.delta || "" };
      } else {
        state.streaming.text += d.delta || "";
      }
      renderActiveMission();
    } catch {}
  });

  es.addEventListener("stream_end", (e) => {
    try {
      const d = JSON.parse(e.data);
      if (d.mission_id === state.activeMissionId) {
        state.streaming = null;
        renderActiveMission();
      }
    } catch {}
  });

  es.addEventListener("tool_call", (e) => {
    try {
      const d = JSON.parse(e.data);
      if (d.mission_id === state.activeMissionId) {
        state.liveTools.push(d);
        renderActiveMission();
      }
    } catch {}
  });
}

// -- Events & Startup --------------------------------------------------------

async function submitGoal(text) {
  const clean = text.trim();
  if (!clean) return;
  if (isMissionActive(state.activeMission)) {
    await api(`/api/missions/${state.activeMissionId}/steer`, {
      method: "POST",
      body: JSON.stringify({ text: clean }),
    });
    await selectMission(state.activeMissionId);
  } else if (state.activeMissionId && state.activeMission) {
    // Same-mission multi-turn follow-up!
    await api(`/api/missions/${state.activeMissionId}/followup`, {
      method: "POST",
      body: JSON.stringify({ text: clean }),
    });
    await selectMission(state.activeMissionId);
  } else {
    const res = await api("/api/missions", { method: "POST", body: JSON.stringify({ goal: clean }) });
    await refreshBootstrap();
    await selectMission(res.mission.mission_id);
  }
}

$("composerForm").onsubmit = async (e) => {
  e.preventDefault();
  const inp = $("goalInput");
  const txt = inp.value;
  inp.value = "";
  await submitGoal(txt);
};

$("goalInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("composerForm").requestSubmit();
  }
});

$("newMissionBtn").onclick = () => {
  state.activeMissionId = null;
  state.activeMission = null;
  state.tasks = [];
  state.messages = [];
  state.approvals = [];
  state.deliverables = [];
  state.streaming = null;
  renderMissionList();
  renderActiveMission();
  $("goalInput").focus();
};

$("stopMissionBtn").onclick = async () => {
  if (!state.activeMissionId) return;
  await api(`/api/missions/${state.activeMissionId}/stop`, { method: "POST", body: "{}" });
  await selectMission(state.activeMissionId);
};

$("langToggleBtn").onclick = async () => {
  const nextLang = state.lang === "zh" ? "en" : "zh";
  await api("/api/config", { method: "PUT", body: JSON.stringify({ language: nextLang }) });
  await refreshBootstrap();
};

document.querySelectorAll("[data-drawer]").forEach((btn) => {
  btn.onclick = () => openDrawer(btn.dataset.drawer);
});
$("closeDrawerBtn").onclick = closeDrawer;
$("drawerBackdrop").onclick = closeDrawer;

(async function init() {
  await refreshBootstrap();
  connectSSE();
  if (state.bootstrap?.missions?.length) {
    await selectMission(state.bootstrap.missions[0].mission_id);
  } else {
    renderActiveMission();
  }
})();
