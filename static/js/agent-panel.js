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
        showToast(launch.reason || "任务还没有交出去，请看窗口里还差哪一步", "error");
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
  const brief = data.brief || [];
  statusEl.textContent = brief[0] || ("现在是第 " + data.stage + " 步：" + (data.stage_name || "") + "。");
  if (meta) {
    meta.dataset.locked = "1";
    const waitText = data.waiting_for_reply ? "正在等你回复。" : "现在不用回复。";
    meta.textContent = waitText + "下面是这一步要做的事。";
  }
  const lines = brief.length > 1 ? brief.slice(1) : (brief.length ? brief : ["这一步的说明还没写出来。"]);
  log.innerHTML = lines.map(function (line) {
    return "<div class=\"agent-log-item\"><div class=\"agent-log-title\">" + escapeHtml(line) + "</div></div>";
  }).join("");
  log.scrollTop = log.scrollHeight;
}

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}
