let canvasRev = 0;
let canvasPollTimer = null;
let canvasReloadQueued = false;

function canvasEditorBusy() {
  if (typeof dragState !== "undefined" && dragState) return true;
  if (typeof panState !== "undefined" && panState) return true;
  if (typeof middlePan !== "undefined" && middlePan) return true;
  if (typeof dragConn !== "undefined" && dragConn) return true;
  if (typeof connectionMode !== "undefined" && connectionMode) return true;
  const el = document.activeElement;
  if (!el) return false;
  const tag = (el.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") return true;
  if (el.isContentEditable) return true;
  return false;
}

async function reloadCanvasFromServer() {
  if (typeof reloadImportedEditor === "function") {
    await reloadImportedEditor();
    return;
  }
  if (typeof loadProjectInfo === "function") await loadProjectInfo();
  if (typeof loadNodes === "function") await loadNodes();
}

async function pollCanvasRevision() {
  try {
    const res = await fetch("/api/canvas/revision", { cache: "no-store" });
    const data = await res.json();
    const rev = Number(data && data.rev) || 0;
    if (!canvasRev) {
      canvasRev = rev;
      return;
    }
    if (rev === canvasRev) {
      canvasReloadQueued = false;
      return;
    }
    if (data.writer && data.writer !== "flow") {
      canvasRev = rev;
      return;
    }
    if (canvasEditorBusy()) {
      canvasReloadQueued = true;
      return;
    }
    canvasRev = rev;
    canvasReloadQueued = false;
    await reloadCanvasFromServer();
    if (typeof setStatus === "function") setStatus("画布已按最新流程图刷新");
  } catch (err) {
    /* 轮询失败不打断当前编辑 */
  }
}

async function restoreLastBackup() {
  const ok = window.confirm("切回上次自动备份？当前工程会先再备份一份。");
  if (!ok) return;
  try {
    const res = await fetch("/api/backups/restore", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
    await reloadCanvasFromServer();
    if (data.revision && data.revision.rev) canvasRev = data.revision.rev;
    const msg = "已切回备份 " + (data.restored || "") + (data.backup ? "，刚才的工程备份为 " + data.backup : "");
    if (typeof setStatus === "function") setStatus(msg);
    if (typeof showToast === "function") showToast(msg, "ok");
  } catch (err) {
    if (typeof showToast === "function") showToast("切回备份失败：" + err.message, "error");
  }
}

function startCanvasPoll() {
  if (canvasPollTimer) clearInterval(canvasPollTimer);
  pollCanvasRevision();
  canvasPollTimer = setInterval(function () {
    if (canvasReloadQueued && !canvasEditorBusy()) {
      pollCanvasRevision();
      return;
    }
    pollCanvasRevision();
  }, 1500);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", startCanvasPoll);
} else {
  startCanvasPoll();
}
