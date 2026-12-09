/* OrgOS v2 Minimalist Workbench — Live SSE, Mid-Turn Steering & Progressive Drawers */

const state = {
  bootstrap: null,
  activeMissionId: null,
  activeMission: null,
  tasks: [],
  messages: [],
  approvals: [],
  deliverables: [],
  liveTools: [],
  openDrawer: null,
  previewFile: null,
};

const $ = (id) => document.getElementById(id);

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
    .replace(/>/g, "&gt;");
}

function renderMarkdownLite(text) {
  let html = escapeHtml(text);
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/^### (.+)$/gm, "<strong>$1</strong>");
  return html;
}

function isMissionActive(m) {
  return m && ["planning", "executing", "synthesizing", "evolving"].includes(m.status);
}

// -- Bootstrap & Rendering ---------------------------------------------------

async function refreshBootstrap() {
  state.bootstrap = await api("/api/bootstrap");
  const cfg = state.bootstrap.config;
  document.documentElement.dataset.theme = cfg.theme || "auto";
  $("companyName").textContent = cfg.company_name || "OrgOS Studio";
  $("countRoles").textContent = state.bootstrap.roles.length;
  $("countSkills").textContent = state.bootstrap.skills.length;
  $("countMemory").textContent = state.bootstrap.memory.length;
  $("countDeliverables").textContent = state.bootstrap.deliverables.length;

  const mb = $("modeBadge");
  if (state.bootstrap.mode === "openai") {
    mb.textContent = `Live · ${cfg.model}`;
    mb.classList.add("live");
  } else {
    mb.textContent = "Local Demo · Configure API";
    mb.classList.remove("live");
  }
  $("evoBadge").textContent = cfg.self_evolution_mode ? "Self-Evolution ON" : "Self-Evolution OFF";

  renderMissionList();
  renderQuickChips();
  if (state.openDrawer) renderDrawer(state.openDrawer);
}

function renderMissionList() {
  const list = $("missionList");
  const missions = state.bootstrap?.missions || [];
  if (!missions.length) {
    list.innerHTML = `<div style="padding:8px 10px;color:var(--muted);font-size:12px;">No missions yet.</div>`;
    return;
  }
  list.innerHTML = missions
    .map(
      (m) => `
      <button class="mission-item ${m.mission_id === state.activeMissionId ? "active" : ""}" data-mid="${m.mission_id}">
        <span class="mission-dot ${m.status}"></span>
        <span class="mission-item-title">${escapeHtml(m.title)}</span>
      </button>`
    )
    .join("");

  list.querySelectorAll(".mission-item").forEach((btn) => {
    btn.onclick = () => selectMission(btn.dataset.mid);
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

  if (!m) {
    $("activeMissionTitle").textContent = "Ready for a new company goal";
    const sb = $("activeMissionStatus");
    sb.textContent = "idle";
    sb.className = "status-badge";
    empty.classList.remove("hidden");
    msgsEl.innerHTML = "";
    dag.classList.add("hidden");
    stopBtn.classList.add("hidden");
    composer.classList.remove("steering-mode");
    input.placeholder = "Describe a company goal… (use {role:id} or {skill:name} for direct invocation; Enter to send)";
    sendBtn.textContent = "Run";
    return;
  }

  empty.classList.add("hidden");
  $("activeMissionTitle").textContent = m.title;
  const sb = $("activeMissionStatus");
  sb.textContent = m.status;
  sb.className = `status-badge ${m.status}`;

  const active = isMissionActive(m);
  stopBtn.classList.toggle("hidden", !active);
  composer.classList.toggle("steering-mode", active);
  if (active) {
    input.placeholder = "Mission running — type mid-turn steering update to inject live (Enter to steer)…";
    sendBtn.textContent = "Steer";
  } else {
    input.placeholder = "Start a new company mission… (Enter to run)";
    sendBtn.textContent = "New Run";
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
          <span style="color:var(--muted)">(${t.status})</span>
        </div>`
      )
      .join("");
  } else {
    dag.classList.add("hidden");
  }

  // Messages + Inline Pending Approvals + Deliverables bar
  const blocks = [];
  for (const msg of state.messages) {
    if (msg.kind === "approval_request") continue; // Rendered via live approvals below
    const cls = [
      "msg-card",
      msg.role === "user" ? "user" : "",
      msg.kind === "steering" ? "steering" : "",
      msg.kind === "evolution" ? "evolution" : "",
      msg.kind === "error" ? "error" : "",
    ].join(" ");
    blocks.push(`
      <div class="${cls}">
        <div class="msg-meta">
          <span class="msg-actor">${escapeHtml(msg.actor || msg.role)}</span>
          <span>${escapeHtml(msg.kind)}</span>
        </div>
        <div class="msg-body">${renderMarkdownLite(msg.content)}</div>
      </div>
    `);
  }

  // Live tool activity pills during execution
  if (active && state.liveTools.length) {
    blocks.push(`
      <div class="msg-card">
        <div class="msg-meta"><span class="msg-actor">Live Execution</span><span>recent tool calls</span></div>
        <div class="tool-pills">
          ${state.liveTools.slice(-8).map((t) => `<span class="tool-pill">${escapeHtml(t.actor)} → ${escapeHtml(t.tool)} [${t.status}]</span>`).join("")}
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
          <span>${escapeHtml(apr.actor)} requests <code>${escapeHtml(apr.tool_name)}</code></span>
          <span style="margin-left:auto;font-size:12px;color:var(--muted)">${escapeHtml(apr.status)}</span>
        </div>
        <div style="font-size:12px;color:var(--muted)">${escapeHtml(apr.risk_report?.reason || "")}</div>
        <div class="approval-cmd">${escapeHtml(apr.action_summary)}</div>
        ${
          pending
            ? `<div class="approval-actions">
                 <button class="btn btn-ok btn-sm" data-apr="${apr.approval_id}" data-ok="1">Approve & Execute</button>
                 <button class="btn btn-danger btn-sm" data-apr="${apr.approval_id}" data-ok="0">Reject</button>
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
        <div class="msg-meta"><span class="msg-actor">Deliverables</span><span>${state.deliverables.length} file(s)</span></div>
        <div class="tool-pills">
          ${state.deliverables
            .map(
              (d) =>
                `<button class="chip" data-open-file="${escapeHtml(d.rel_path)}">📄 ${escapeHtml(d.rel_path)}</button>`
            )
            .join("")}
        </div>
      </div>
    `);
  }

  msgsEl.innerHTML = blocks.join("");

  // Bind approval & deliverable buttons
  msgsEl.querySelectorAll("[data-apr]").forEach((btn) => {
    btn.onclick = async () => {
      await api(`/api/approvals/${btn.dataset.apr}`, {
        method: "POST",
        body: JSON.stringify({ approved: btn.dataset.ok === "1" }),
      });
      await selectMission(state.activeMissionId);
    };
  });
  msgsEl.querySelectorAll("[data-open-file]").forEach((btn) => {
    btn.onclick = () => openDeliverablePreview(btn.dataset.openFile);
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
  state.previewFile = data;
  openDrawer("deliverables");
}

function renderDrawer(kind) {
  const body = $("drawerBody");
  const title = $("drawerTitle");
  const b = state.bootstrap;
  if (!b) return;

  if (kind === "org") {
    title.textContent = "Organization & Roles (org/roles/*.md)";
    body.innerHTML = `
      <div class="panel-card">
        <div class="panel-row"><strong>Company Charter (company.md)</strong><button class="btn btn-sm btn-primary" id="saveCompanyBtn">Save Charter</button></div>
        <div class="field"><textarea id="companyMdInput">${escapeHtml(b.company_md)}</textarea></div>
      </div>
      <div class="panel-card">
        <strong>Recruit New Specialist Role</strong>
        <div class="field"><label>ID (slug)</label><input id="newRoleId" placeholder="e.g. growth-lead" /></div>
        <div class="field"><label>Name</label><input id="newRoleName" placeholder="Growth Lead" /></div>
        <div class="field"><label>Department</label><input id="newRoleDept" value="Specialists" /></div>
        <div class="field"><label>Description</label><input id="newRoleDesc" placeholder="What this role owns" /></div>
        <div class="field"><label>System Prompt</label><textarea id="newRolePrompt" placeholder="Role operating instructions..."></textarea></div>
        <button class="btn btn-primary btn-sm" id="addRoleBtn">Create Role (.md)</button>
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
              ${r.builtin ? "" : `<button class="btn btn-sm btn-danger" data-del-role="${escapeHtml(r.id)}">Delete</button>`}
            </div>
          </div>`
        )
        .join("")}
    `;
    $("saveCompanyBtn").onclick = async () => {
      await api("/api/company", { method: "PUT", body: JSON.stringify({ content: $("companyMdInput").value }) });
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
    title.textContent = "Self-Evolving Skills (skills/*/skill.md)";
    body.innerHTML = `
      <div class="panel-card">
        <strong>Author New Skill</strong>
        <div class="field"><label>Name (slug)</label><input id="newSkillName" placeholder="e.g. api-audit" /></div>
        <div class="field"><label>Description (trigger condition)</label><input id="newSkillDesc" placeholder="When to load this skill..." /></div>
        <div class="field"><label>Instructions (Markdown)</label><textarea id="newSkillBody" placeholder="# Steps&#10;1. ..."></textarea></div>
        <button class="btn btn-primary btn-sm" id="addSkillBtn">Save Skill</button>
      </div>
      ${b.skills
        .map(
          (s) => `
          <div class="panel-card">
            <div class="panel-row">
              <strong>🧬 ${escapeHtml(s.name)} <span style="color:var(--muted)">v${s.version}</span></strong>
              <span class="status-badge ${s.verified ? "completed" : ""}">${s.verified ? "verified" : "draft"}</span>
            </div>
            <div style="font-size:12px;color:var(--muted)">${escapeHtml(s.description)}</div>
            <div class="panel-row">
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                ${s.verified ? "" : `<button class="btn btn-sm btn-ok" data-verify-skill="${escapeHtml(s.name)}">Verify</button>`}
                ${(s.backups || [])
                  .slice(-2)
                  .map(
                    (bk) =>
                      `<button class="btn btn-sm" data-rb-skill="${escapeHtml(s.name)}" data-rb-file="${escapeHtml(bk)}">Rollback ${escapeHtml(bk)}</button>`
                  )
                  .join("")}
              </div>
              <button class="btn btn-sm btn-danger" data-del-skill="${escapeHtml(s.name)}">Delete</button>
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
    title.textContent = "Evolution & Company Memory";
    body.innerHTML = `
      <div class="panel-card">
        <strong>Add Verified Memory Fact</strong>
        <div class="field"><label>Scope</label>
          <select id="newMemScope">
            <option value="evolution">evolution (auto-injected every mission)</option>
            <option value="company">company</option>
            <option value="project">project</option>
          </select>
        </div>
        <div class="field"><label>Key</label><input id="newMemKey" placeholder="e.g. python-runtime" /></div>
        <div class="field"><label>Verified Fact</label><textarea id="newMemContent" placeholder="Concise verified fact..."></textarea></div>
        <button class="btn btn-primary btn-sm" id="addMemBtn">Save Fact</button>
      </div>
      ${
        b.memory.length
          ? b.memory
              .map(
                (e) => `
              <div class="panel-card">
                <div class="panel-row">
                  <strong>[${escapeHtml(e.scope)}] ${escapeHtml(e.key)}</strong>
                  <button class="btn btn-sm btn-danger" data-del-mem-scope="${escapeHtml(e.scope)}" data-del-mem-key="${escapeHtml(e.key)}">Delete</button>
                </div>
                <div style="font-size:12px;white-space:pre-wrap">${escapeHtml(e.content)}</div>
              </div>`
              )
              .join("")
          : `<div style="color:var(--muted);font-size:13px">No saved memory entries yet. Complete a mission with Self-Evolution ON to distill verified facts automatically.</div>`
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
    title.textContent = "Workspace Deliverables";
    const previewHtml = state.previewFile
      ? `<div class="panel-card">
           <div class="panel-row"><strong>📄 ${escapeHtml(state.previewFile.path)}</strong><button class="btn btn-sm" id="clearPreviewBtn">Close Preview</button></div>
           <div class="file-preview">${escapeHtml(state.previewFile.content)}</div>
         </div>`
      : "";
    body.innerHTML =
      previewHtml +
      (b.deliverables.length
        ? b.deliverables
            .map(
              (d) => `
            <div class="panel-card">
              <div class="panel-row">
                <strong>${escapeHtml(d.rel_path)}</strong>
                <button class="btn btn-sm" data-read-deliv="${escapeHtml(d.rel_path)}">Inspect</button>
              </div>
              <div style="font-size:12px;color:var(--muted)">Role: ${escapeHtml(d.role_id)} · ${escapeHtml(d.summary)}</div>
            </div>`
            )
            .join("")
        : `<div style="color:var(--muted)">No deliverables generated yet.</div>`);

    if ($("clearPreviewBtn")) {
      $("clearPreviewBtn").onclick = () => {
        state.previewFile = null;
        renderDrawer("deliverables");
      };
    }
    body.querySelectorAll("[data-read-deliv]").forEach((btn) => {
      btn.onclick = () => openDeliverablePreview(btn.dataset.readDeliv);
    });
    return;
  }

  if (kind === "settings") {
    title.textContent = "Settings & Provider";
    const cfg = b.config;
    body.innerHTML = `
      <div class="panel-card">
        <strong>OpenAI-Compatible LLM Provider</strong>
        <div class="field"><label>API Base URL</label><input id="cfgBaseUrl" value="${escapeHtml(cfg.api_base_url)}" /></div>
        <div class="field"><label>API Key ${cfg.has_api_key ? `(${escapeHtml(cfg.api_key_masked)})` : "(empty = Local Demo Mode)"}</label><input id="cfgApiKey" type="password" placeholder="Leave blank to keep current, or paste new key" /></div>
        <div class="field"><label>Model</label><input id="cfgModel" value="${escapeHtml(cfg.model)}" /></div>
        <div class="panel-row">
          <button class="btn btn-sm" id="fetchModelsBtn">Fetch Models</button>
          <span id="fetchModelsStatus" style="font-size:12px;color:var(--muted)"></span>
        </div>
      </div>
      <div class="panel-card">
        <strong>Company Autonomy & Self-Growth</strong>
        <div class="field"><label>Company Name</label><input id="cfgCompanyName" value="${escapeHtml(cfg.company_name)}" /></div>
        <div class="field"><label>Execution Mode</label>
          <select id="cfgExecMode">
            <option value="parallel" ${cfg.execution_mode === "parallel" ? "selected" : ""}>Parallel DAG</option>
            <option value="sequential" ${cfg.execution_mode === "sequential" ? "selected" : ""}>Sequential</option>
          </select>
        </div>
        <div class="toggle-row">
          <div><strong>Self-Evolution Mode</strong><div style="font-size:11px;color:var(--muted)">Auto-distill verified facts & evolve skills with .bak backups</div></div>
          <input type="checkbox" id="cfgSelfEvo" ${cfg.self_evolution_mode ? "checked" : ""} />
        </div>
        <div class="toggle-row">
          <div><strong>Auto-Recruit Specialist Roles</strong><div style="font-size:11px;color:var(--muted)">Let CEO create new org/roles/*.md specialists when needed</div></div>
          <input type="checkbox" id="cfgAutoRecruit" ${cfg.auto_recruit_roles ? "checked" : ""} />
        </div>
        <div class="field"><label>Theme</label>
          <select id="cfgTheme">
            <option value="auto" ${cfg.theme === "auto" ? "selected" : ""}>Auto</option>
            <option value="light" ${cfg.theme === "light" ? "selected" : ""}>Light</option>
            <option value="dark" ${cfg.theme === "dark" ? "selected" : ""}>Dark</option>
          </select>
        </div>
        <button class="btn btn-primary" id="saveSettingsBtn">Save Settings</button>
      </div>
    `;
    $("saveSettingsBtn").onclick = async () => {
      const payload = {
        api_base_url: $("cfgBaseUrl").value.trim(),
        model: $("cfgModel").value.trim(),
        company_name: $("cfgCompanyName").value.trim(),
        execution_mode: $("cfgExecMode").value,
        self_evolution_mode: $("cfgSelfEvo").checked,
        auto_recruit_roles: $("cfgAutoRecruit").checked,
        theme: $("cfgTheme").value,
      };
      const newKey = $("cfgApiKey").value.trim();
      if (newKey) payload.api_key = newKey;
      await api("/api/config", { method: "PUT", body: JSON.stringify(payload) });
      await refreshBootstrap();
      closeDrawer();
    };
    $("fetchModelsBtn").onclick = async () => {
      $("fetchModelsStatus").textContent = "Fetching…";
      try {
        const res = await api("/api/config/fetch-models", { method: "POST", body: "{}" });
        $("fetchModelsStatus").textContent = `Found ${res.models.length} models`;
        if (res.models.length) $("cfgModel").value = res.models[0];
      } catch (e) {
        $("fetchModelsStatus").textContent = e.message;
      }
    };
  }
}

// -- Live SSE Stream ---------------------------------------------------------

function connectSSE() {
  const es = new EventSource("/api/events");
  const reloadIfCurrent = async (data) => {
    await refreshBootstrap();
    if (data?.mission_id && data.mission_id === state.activeMissionId) {
      await selectMission(state.activeMissionId);
    } else if (data?.mission?.mission_id && data.mission.mission_id === state.activeMissionId) {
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
  ]) {
    es.addEventListener(ev, (e) => {
      try {
        reloadIfCurrent(JSON.parse(e.data));
      } catch {}
    });
  }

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
  renderMissionList();
  renderActiveMission();
  $("goalInput").focus();
};

$("stopMissionBtn").onclick = async () => {
  if (!state.activeMissionId) return;
  await api(`/api/missions/${state.activeMissionId}/stop`, { method: "POST", body: "{}" });
  await selectMission(state.activeMissionId);
};

document.querySelectorAll("[data-drawer]").forEach((btn) => {
  btn.onclick = () => openDrawer(btn.dataset.drawer);
});
$("closeDrawerBtn").onclick = closeDrawer;
$("drawerBackdrop").onclick = closeDrawer;

document.querySelectorAll(".starter-card").forEach((card) => {
  card.onclick = () => submitGoal(card.dataset.goal);
});

(async function init() {
  await refreshBootstrap();
  connectSSE();
  if (state.bootstrap?.missions?.length) {
    await selectMission(state.bootstrap.missions[0].mission_id);
  } else {
    renderActiveMission();
  }
})();
