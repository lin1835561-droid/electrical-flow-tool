let agentPollTimer = null;
let agentMode = "parts";

function switchAgentMode(mode) {
  agentMode = mode === "draw" ? "draw" : "parts";
  const partsBox = document.getElementById("agent-parts-box");
  const drawBox = document.getElementById("agent-draw-box");
  const partsBtn = document.getElementById("btn-mode-parts");
  const drawBtn = document.getElementById("btn-mode-draw");
  const reply = document.querySelector(".agent-reply");
  if (partsBox) partsBox.style.display = agentMode === "parts" ? "flex" : "none";
  if (drawBox) drawBox.style.display = agentMode === "draw" ? "flex" : "none";
  if (partsBtn) partsBtn.classList.toggle("active", agentMode === "parts");
  if (drawBtn) drawBtn.classList.toggle("active", agentMode === "draw");
  if (reply) reply.style.display = agentMode === "parts" ? "flex" : "none";
  const statusEl = document.getElementById("agent-status");
  const meta = document.getElementById("agent-meta");
  const log = document.getElementById("agent-transcript");
  if (agentMode === "draw") {
    if (statusEl) statusEl.textContent = "先把设备动作说完或写完。点确认开始画之后，才会改画布。";
    if (meta) meta.textContent = "";
    if (log && log.dataset.mode !== "draw") log.innerHTML = "";
    if (log) log.dataset.mode = "draw";
    return;
  }
  if (log) log.dataset.mode = "parts";
  refreshAgentSession();
}

function confirmDrawFlow() {
  const box = document.getElementById("agent-draw-text");
  const text = box ? box.value : "";
  fetch("/api/flow/draw-from-text", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: text, confirmed: true }),
  })
    .then(function (res) { return res.json().then(function (data) { return { ok: res.ok, data: data }; }); })
    .then(function (result) {
      if (!result.ok) {
        showToast(result.data.error || "画图失败", "error");
        return;
      }
      const brief = result.data.brief || [];
      const statusEl = document.getElementById("agent-status");
      const log = document.getElementById("agent-transcript");
      if (statusEl) statusEl.textContent = brief[0] || "已经画到画布上。";
      if (log) {
        log.dataset.mode = "draw";
        log.innerHTML = brief.map(function (line) {
          return "<div class=\"agent-log-item\"><div class=\"agent-log-title\">" + escapeHtml(line) + "</div></div>";
        }).join("");
      }
      if (typeof reloadImportedEditor === "function") reloadImportedEditor();
      if (result.data.revision && result.data.revision.rev && typeof canvasRev !== "undefined") {
        canvasRev = result.data.revision.rev;
      }
      showToast(brief[0] || "已经画到画布上", "ok");
    })
    .catch(function () { showToast("画图失败", "error"); });
}

function openAgentPanel() {
  const panel = document.getElementById("agent-panel");
  if (panel) panel.style.display = "flex";
  switchAgentMode(agentMode);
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
  if (agentMode === "draw") return;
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
