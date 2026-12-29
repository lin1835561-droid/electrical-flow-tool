let agentPollTimer = null;

function openAgentPanel() {
  const panel = document.getElementById("agent-panel");
  if (panel) panel.style.display = "flex";
  refreshAgentSession();
  loadAgentChoices();
  if (agentPollTimer) clearInterval(agentPollTimer);
  agentPollTimer = setInterval(refreshAgentSession, 1200);
}

function closeAgentPanel() {
  const panel = document.getElementById("agent-panel");
  if (panel) panel.style.display = "none";
  if (agentPollTimer) {
    clearInterval(agentPollTimer);
    agentPollTimer = null;
  }
}

function loadAgentChoices() {
  fetch("/api/agent/agents")
    .then(function (res) { return res.json(); })
    .then(function (data) {
      const agents = data.agents || [];
      const meta = document.getElementById("agent-meta");
      if (!meta || meta.dataset.locked === "1") return;
      const bits = agents.map(function (item) {
        return item.label + (item.installed ? "：已找到程序" : "：本机未找到程序");
      });
      meta.textContent = bits.join("  ·  ");
    })
    .catch(function () {});
}

function startPartsWork() {
  const libDir = (document.getElementById("agent-lib-dir") || {}).value || "";
  const agent = (document.getElementById("agent-choice") || {}).value || "api";
  fetch("/api/agent/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ lib_dir: libDir, agent_name: agent, mode: agent === "api" ? "api" : "local_agent" }),
  })
    .then(function (res) { return res.json().then(function (data) { return { ok: res.ok, data: data }; }); })
    .then(function (result) {
      if (!result.ok) {
        showToast(result.data.error || "启动失败", "error");
        return;
      }
      const launch = result.data.launch || {};
      if (launch.agent_id && !launch.task_handed) {
        showToast(launch.reason || "任务还没有交给该 Agent，请看窗口里的剩余步骤", "error");
      } else {
        showToast("要料工作已启动", "ok");
      }
      renderAgentSession(result.data);
    })
    .catch(function () { showToast("启动失败", "error"); });
}

function replyAgent() {
  const box = document.getElementById("agent-reply-text");
  const text = box ? box.value : "";
  fetch("/api/agent/reply", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: text }),
  })
    .then(function (res) { return res.json().then(function (data) { return { ok: res.ok, data: data }; }); })
    .then(function (result) {
      if (!result.ok) {
        showToast(result.data.error || "回复失败", "error");
        return;
      }
      if (box) box.value = "";
      renderAgentSession(result.data);
    })
    .catch(function () { showToast("回复失败", "error"); });
}

function refreshAgentSession() {
  fetch("/api/agent/session")
    .then(function (res) { return res.json(); })
    .then(renderAgentSession)
    .catch(function () {});
}

function renderAgentSession(data) {
  const statusEl = document.getElementById("agent-status");
  const meta = document.getElementById("agent-meta");
  const log = document.getElementById("agent-transcript");
  if (!statusEl || !log) return;
  if (!data || !data.session_id) {
    statusEl.textContent = "尚未启动。Agent 也可以直接接入，接入后会从当前环节继续。";
    log.innerHTML = "";
    return;
  }
  const waitText = data.waiting_for_reply ? "等待回复" : "不等待回复";
  const paths = data.result_paths || {};
  const pathText = paths.csv || paths.draft || paths.check || "尚无结果文件";
  statusEl.textContent = "当前环节：" + (data.stage_name || "") + "（第 " + data.stage + " 步） · " + waitText + " · 结果：" + pathText;
  if (meta) {
    meta.dataset.locked = "1";
    const launch = data.launch || {};
    const surface = data.context_surface === "agent" ? "在 Agent 软件中交互" : "在本窗口显示上下文";
    const launchText = launch.reason ? (" · " + launch.reason) : "";
    const handed = launch.task_handed ? " · 任务已交给 Agent" : (launch.agent_id ? " · 任务尚未交给 Agent" : "");
    const remain = (launch.remaining_setup && launch.remaining_setup.length)
      ? (" · 还差：" + launch.remaining_setup.join("；"))
      : "";
    meta.textContent = "接入：" + (data.agent_name || data.mode || "") + " · " + surface + launchText + handed + remain;
  }
  const rows = data.transcript || [];
  log.innerHTML = rows.map(function (item) {
    const detail = item.detail == null ? "" : (typeof item.detail === "string" ? item.detail : JSON.stringify(item.detail, null, 2));
    return "<div class=\"agent-log-item\"><div class=\"agent-log-title\">" +
      escapeHtml(item.title || item.kind || "") +
      "</div><pre class=\"agent-log-detail\">" + escapeHtml(detail) + "</pre></div>";
  }).join("");
  log.scrollTop = log.scrollHeight;
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}
