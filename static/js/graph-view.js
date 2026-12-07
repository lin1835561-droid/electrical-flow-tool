// 图导航：查通路（Route Probe）+ 点亮下游（Reach）—— phase3-update2-023
// T024 增补：① 流向光带（分层波浪流，跑一遍就停，可重播）
//            ② 起点写明可换 + Shift+点 快捷查通路
// ============================================================
// 定位：第 1 档「读图」能力，与体检（health-check.js）互补 ——
//   体检回答「图对不对」，本文件回答「这条线是怎么走的 / 改这一步会连带影响谁」。
//
// 四条设计约束（都不许破坏）：
//   ① **不改 editor.js**：用「捕获阶段监听 + stopPropagation」拦画布点击，
//      用 MutationObserver 在每次重绘后重贴高亮 class。
//   ② **不改连线颜色**：成功绿 / 失败红是用户明确要求保留的；
//      高亮一律只做「加粗 + 提亮」，光带是叠在最上层的**中性白**，不冒充语义色。
//   ③ **只读**：不写任何数据、不发任何 API 请求。
//   ④ **光带层必须跟随视图变换**：editor.js 的 applyZoom() 只处理它自己那 5 个
//      图层，flow-layer 不在名单里 → 这里镜像连线层的 transform，光才不会跑偏。
// ============================================================

var GV_MODE_REACH = "reach";   // 点亮下游
var GV_MODE_ROUTE = "route";   // 查通路

var GV_FLOW_STEP_MS = 220;     // 每深一层，光带晚出发多久 —— 这就是"波浪"的来源

var gvMode = null;        // null | "reach" | "route"
var gvRootId = null;      // 起点（reach 的根 / route 的起点）
var gvOnNodes = {};       // node_id -> true（要提亮的块）
var gvOnEdges = {};       // 边键 -> true（要提亮的连线）
var gvDepth = {};         // node_id -> 离起点几跳（光带的延迟按它算）
var gvHint = "";          // 面板上的说明行
var gvPickingRoot = false; // route 模式下"正在等用户点新起点"

var gvFlowEls = {};       // 边键 -> 光带 <path> 元素
var gvFlowSig = "";       // 当前光带集合的指纹（变了才重建 → 拖节点时不闪）

// ---------- 图遍历 ----------

// 边直接取自 svg-render.js 的 deriveConnections（outcomes 优先 + flow 兜底）。
// 不自己解析数据 —— 保证「肉眼看到的线」和「导航走的线」永远是同一份。
function gvEdges() {
  if (typeof deriveConnections !== "function") return [];
  return deriveConnections((typeof nodes !== "undefined" && nodes) ? nodes : []);
}

function gvEdgeKey(e) {
  return e.sourceId + "|" + e.actionType + "|" + e.targetId;
}

function gvAdjacency() {
  var adj = {};
  gvEdges().forEach(function (e) {
    if (!adj[e.sourceId]) adj[e.sourceId] = [];
    adj[e.sourceId].push(e);
  });
  return adj;
}

// 最短通路（按连线条数最少），返回经过的边数组；不可达返回 null
function gvFindPath(fromId, toId) {
  if (fromId === toId) return [];
  var adj = gvAdjacency();
  var prev = {};     // targetId -> { from, edge }
  var seen = {};
  seen[fromId] = true;
  var q = [fromId];
  while (q.length) {
    var c = q.shift();
    var list = adj[c] || [];
    for (var i = 0; i < list.length; i++) {
      var e = list[i];
      if (seen[e.targetId]) continue;
      seen[e.targetId] = true;
      prev[e.targetId] = { from: c, edge: e };
      if (e.targetId === toId) {
        var path = [];
        var cur = toId;
        while (prev[cur]) { path.unshift(prev[cur].edge); cur = prev[cur].from; }
        return path;
      }
      q.push(e.targetId);
    }
  }
  return null;
}

function gvName(id) {
  var n = (typeof findNode === "function") ? findNode(id) : null;
  return "#" + id + (n && n.name ? " " + n.name : "");
}

// 只要名字，不要 #编号（面板起点行用：编号和名字分开放，样式才好控）
function gvNodeName(id) {
  var n = (typeof findNode === "function") ? findNode(id) : null;
  return (n && n.name) ? n.name : "";
}

// ---------- 高亮计算与贴 class ----------

function gvComputeReach() {
  gvOnNodes = {};
  gvOnEdges = {};
  gvDepth = {};
  if (gvRootId === null || gvRootId === undefined) return;

  var adj = gvAdjacency();
  gvOnNodes[gvRootId] = true;
  gvDepth[gvRootId] = 0;

  // BFS 顺便记层号：光带的"出发时间"按层号排 → 一道道往下游推，像水波
  var q = [gvRootId];
  while (q.length) {
    var c = q.shift();
    (adj[c] || []).forEach(function (e) {
      if (!gvOnNodes[e.targetId]) {
        gvOnNodes[e.targetId] = true;
        gvDepth[e.targetId] = (gvDepth[c] || 0) + 1;
        q.push(e.targetId);
      }
    });
  }

  // 下游的线 = 所有「起点落在可达集合内」的边（它们的目标必然也在集合内）
  gvEdges().forEach(function (e) {
    if (gvOnNodes[e.sourceId]) gvOnEdges[gvEdgeKey(e)] = true;
  });
}

// 按一条路径（边数组）铺设层号：起点 0，沿路径逐跳 +1
function gvSetPathDepths(path) {
  gvDepth = {};
  if (!path || !path.length) return;
  gvDepth[path[0].sourceId] = 0;
  path.forEach(function (e) {
    gvDepth[e.targetId] = (gvDepth[e.sourceId] || 0) + 1;
  });
}

// 把算好的结果贴到 DOM 上。只加/去 class，绝不改任何 stroke 色值。
function gvPaint() {
  var active = (gvMode !== null);
  var i, id, k;

  var nodeEls = document.querySelectorAll("#nodes-layer .node");
  for (i = 0; i < nodeEls.length; i++) {
    var el = nodeEls[i];
    el.classList.remove("hl-on", "hl-dim");
    if (!active) continue;
    id = Number(el.getAttribute("data-node-id"));
    el.classList.add(gvOnNodes[id] ? "hl-on" : "hl-dim");
  }

  var connEls = document.querySelectorAll("#connections-layer .connection");
  for (i = 0; i < connEls.length; i++) {
    var ce = connEls[i];
    ce.classList.remove("hl-on", "hl-dim");
    if (!active) continue;
    k = Number(ce.getAttribute("data-source-id")) + "|" +
        ce.getAttribute("data-action-type") + "|" +
        Number(ce.getAttribute("data-target-id"));
    ce.classList.add(gvOnEdges[k] ? "hl-on" : "hl-dim");
  }

  // 高亮贴完就铺光带。注意：光带元素**只在集合变化时重建**，
  // 否则拖节点时每一帧都会重启动画 → 满屏闪。
  gvBuildFlow(false);
}

// ---------- 流向光带（分层波浪流）----------

function gvDepthOfEdgeKey(k) {
  var src = Number(String(k).split("|")[0]);
  return gvDepth[src] || 0;
}

function gvFlowSignature() {
  return gvRootId + "|" + Object.keys(gvOnEdges).sort().join(",");
}

function gvClearFlow() {
  var layer = document.getElementById("flow-layer");
  if (layer) { while (layer.firstChild) layer.removeChild(layer.firstChild); }
  gvFlowEls = {};
}

// replay=true 时不问指纹、强制重建（重播按钮用）
function gvBuildFlow(replay) {
  var layer = document.getElementById("flow-layer");
  if (!layer) return;

  if (gvMode === null) { gvClearFlow(); gvFlowSig = ""; return; }

  var sig = gvFlowSignature();
  if (replay || sig !== gvFlowSig) {
    gvClearFlow();          // 重建 → 动画从头开始
    gvFlowSig = sig;
  }

  var wanted = {};
  var connEls = document.querySelectorAll("#connections-layer .connection");
  var i, ce, k, srcPath, d, el;

  for (i = 0; i < connEls.length; i++) {
    ce = connEls[i];
    k = Number(ce.getAttribute("data-source-id")) + "|" +
        ce.getAttribute("data-action-type") + "|" +
        Number(ce.getAttribute("data-target-id"));
    if (!gvOnEdges[k]) continue;

    srcPath = ce.querySelector(".connection-path");
    if (!srcPath) continue;
    d = srcPath.getAttribute("d");     // **直接复制原线路径** —— 保证像素级重合
    if (!d) continue;

    wanted[k] = true;
    el = gvFlowEls[k];
    if (!el) {
      el = document.createElementNS("http://www.w3.org/2000/svg", "path");
      el.setAttribute("class", "flow-overlay");
      el.setAttribute("pathLength", "100");   // 归一化：不管线多长，光点都跑满一条线
      el.setAttribute("fill", "none");
      // 越下游越晚出发 → 波浪推进
      el.style.animationDelay = (gvDepthOfEdgeKey(k) * GV_FLOW_STEP_MS) + "ms";
      layer.appendChild(el);
      gvFlowEls[k] = el;
    }
    // 元素复用时只更新几何 —— 动画不重启，所以拖节点不会闪
    if (el.getAttribute("d") !== d) el.setAttribute("d", d);
  }

  // 清掉本轮不再需要的
  Object.keys(gvFlowEls).forEach(function (key) {
    if (wanted[key]) return;
    var e = gvFlowEls[key];
    if (e && e.parentNode) e.parentNode.removeChild(e);
    delete gvFlowEls[key];
  });
}

function gvReplayFlow() {
  gvFlowSig = "";
  gvBuildFlow(true);
}

// ---------- 面板 UI 同步 ----------

function gvSyncUI() {
  var sec = document.getElementById("graph-nav-section");
  if (!sec) return;
  var has = (typeof selectedNodeId !== "undefined") &&
            selectedNodeId !== null && selectedNodeId !== undefined;
  sec.style.display = (has || gvMode !== null) ? "block" : "none";

  var bReach = document.getElementById("btn-reach");
  var bRoute = document.getElementById("btn-route");
  if (bReach) bReach.classList.toggle("active", gvMode === GV_MODE_REACH);
  if (bRoute) bRoute.classList.toggle("active", gvMode === GV_MODE_ROUTE);

  // 起点行：把"白送的起点"写明 —— 这一行就是 T024 要解决的核心问题
  var rootRow = document.getElementById("graph-nav-root");
  var rootName = document.getElementById("graph-nav-root-name");
  var showRoot = gvMode !== null && gvRootId !== null && gvRootId !== undefined;
  if (rootRow) rootRow.style.display = showRoot ? "flex" : "none";
  if (rootName) {
    rootName.textContent = showRoot
      ? ("#" + gvRootId + (gvNodeName(gvRootId) ? " " + gvNodeName(gvRootId) : ""))
      : "";
  }

  // 「换起点」只在查通路时有意义 ——
  // 点亮下游模式下，点别的块本来就等于换根，不需要按钮。
  var bRepick = document.getElementById("btn-repick");
  if (bRepick) bRepick.style.display = (gvMode === GV_MODE_ROUTE) ? "" : "none";

  var hint = document.getElementById("graph-nav-hint");
  if (hint) {
    hint.textContent = gvHint || "";
    hint.style.display = gvHint ? "block" : "none";
  }
}

// 每次画布重绘后调用 —— 重建 DOM 会把 class 冲掉，必须重贴，
// 否则拖一下节点，高亮就没了。
function gvRefresh() {
  var has = (typeof selectedNodeId !== "undefined") &&
            selectedNodeId !== null && selectedNodeId !== undefined;

  if (gvMode === GV_MODE_REACH) {
    // T027：点空白、拖动画布都会把 selectedNodeId 变成 null ——
    // 那只是「取消选中」，不等于「不要点亮了」。高亮必须留着，否则一拖图就灭。
    // 只有真的换了另一个块，才把它当作新起点重算。
    if (has && gvRootId !== selectedNodeId) {
      gvRootId = selectedNodeId;             // 跟随选中：连续点不同块切换很顺手
      gvComputeReach();
      gvHint = "已点亮 " + gvName(gvRootId) + " 及其全部下游（共 " +
               Object.keys(gvOnNodes).length + " 个块），其余已淡出。";
    }
  } else if (gvMode === GV_MODE_ROUTE) {
    // 正在等用户点新起点时，别被这条"跟随选中"搅乱
    if (gvPickingRoot) { gvPaint(); gvSyncUI(); return; }
    // 选中换了块（例如从体检 / 搜索定位过来）→ 以新块为起点重新开始。
    // 注意：route 模式下点画布是被拦截的（= 选终点），不会走到这里，
    // 所以这个分支不会跟「点终点」冲突。
    if (has && gvRootId !== selectedNodeId) {
      gvSetRoot(selectedNodeId);
      return;
    }
  }

  gvPaint();
  gvSyncUI();
}

// 用 rAF 合并高频重绘（拖节点时连线层会被反复重建）
var gvRafPending = false;
function gvScheduleRefresh() {
  if (gvRafPending) return;
  gvRafPending = true;
  var raf = window.requestAnimationFrame || function (fn) { return setTimeout(fn, 16); };
  raf(function () { gvRafPending = false; gvRefresh(); });
}

// ---------- 进入 / 退出 ----------

function gvExit() {
  gvMode = null;
  gvRootId = null;
  gvOnNodes = {};
  gvOnEdges = {};
  gvDepth = {};
  gvHint = "";
  gvPickingRoot = false;
  gvFlowSig = "";
  gvPaint();          // gvMode 已置 null → 内部会把光带层清空
  gvSyncUI();
}

function toggleReach() {
  if (gvMode === GV_MODE_REACH) { gvExit(); setStatus("已取消高亮"); return; }
  if (selectedNodeId === null || selectedNodeId === undefined) return;
  gvMode = GV_MODE_REACH;
  gvRootId = selectedNodeId;
  gvComputeReach();
  gvHint = "已点亮 " + gvName(gvRootId) + " 及其全部下游（共 " +
           Object.keys(gvOnNodes).length + " 个块），其余已淡出。";
  gvPaint();
  gvSyncUI();
  setStatus("已点亮下游：点别的块可切换，再按按钮或 Esc 取消");
}

function toggleRoute() {
  if (gvMode === GV_MODE_ROUTE) { gvExit(); setStatus("已取消查通路"); return; }
  if (selectedNodeId === null || selectedNodeId === undefined) return;
  gvMode = GV_MODE_ROUTE;
  gvPickingRoot = false;
  gvSetRoot(selectedNodeId);   // 起点 = 点按钮那一刻选中的块（面板上会写明，可换）
  setStatus("查通路：请点击终点块");
}

// 设定 / 更换起点：只亮起点，等用户点终点
function gvSetRoot(id) {
  gvRootId = id;
  gvPickingRoot = false;
  gvOnNodes = {};
  gvOnEdges = {};
  gvDepth = {};
  gvOnNodes[id] = true;
  gvDepth[id] = 0;
  gvHint = "起点 " + gvName(id) + "。请在画布上点一个终点块（Esc 取消）。";
  gvPaint();
  gvSyncUI();
}

// 「换起点」按钮：进入等点状态，下一个点中的块当起点
function gvBeginRepick() {
  if (gvMode !== GV_MODE_ROUTE) return;
  gvPickingRoot = true;
  gvHint = "请点一个新的起点块（Esc 取消）。";
  gvSyncUI();
  setStatus("查通路：请点击新的起点块");
}

// Shift+点 快捷：以「当前选中的块」为起点，直接查它到被点块的通路。
// 不按按钮、不进模式 —— 顺手就能查一条。
function gvShiftRoute(fromId, toId) {
  gvMode = GV_MODE_ROUTE;
  gvPickingRoot = false;
  gvRootId = fromId;
  gvSolveRoute(toId);
  setStatus("查通路（Shift+点）：已从当前选中块出发");
}

// 在画布上点了终点
function gvPickRouteTarget(id) {
  if (gvMode !== GV_MODE_ROUTE) return;
  if (id === gvRootId) {
    if (typeof showToast === "function") showToast("起点和终点不能是同一个块", "error");
    return;
  }
  gvSolveRoute(id);
}

// 求「起点 → 指定终点」的通路并高亮
function gvSolveRoute(toId) {
  var path = gvFindPath(gvRootId, toId);

  gvOnNodes = {};
  gvOnEdges = {};
  gvDepth = {};
  gvOnNodes[gvRootId] = true;

  if (!path) {
    gvDepth[gvRootId] = 0;
    gvHint = gvName(gvRootId) + " → " + gvName(toId) +
             "：没有通路（顺着线怎么走都到不了）。换个终点，或按 Esc 退出。";
    gvPaint();
    gvSyncUI();
    if (typeof showToast === "function") showToast("这两个块之间没有通路", "error");
    setStatus("查通路：没有通路");
    return;
  }

  path.forEach(function (e) {
    gvOnNodes[e.sourceId] = true;
    gvOnNodes[e.targetId] = true;
    gvOnEdges[gvEdgeKey(e)] = true;
  });
  gvSetPathDepths(path);       // 光带沿这条路径一跳一跳地流

  var steps = path.map(function (e) {
    return (e.actionType === "on_fail" ? "失败" : "成功") + "→ #" + e.targetId;
  }).join(" · ");
  gvHint = "通路 " + gvName(gvRootId) + " → " + gvName(toId) +
           "：共 " + path.length + " 条连线　" + steps;
  gvPaint();
  gvSyncUI();
  setStatus("查通路：已找到通路（" + path.length + " 条连线）");
}

// ---------- 拦画布点击（捕获阶段，因此不必改 editor.js）----------
// 「查通路」模式要拦（点块 = 选终点 / 选新起点）。
// 「点亮下游」不拦 —— 点块就是正常选中，高亮在重绘后自动跟随。
var gvEmptyDown = null;   // 点亮模式下在空白处按下的位置（用来分辨"点一下"和"拖着走"）

function gvBindCanvas() {
  var svg = document.getElementById("main-svg");
  if (!svg) return;
  svg.addEventListener("mousedown", function (evt) {
    var nodeEl = evt.target.closest ? evt.target.closest(".node") : null;
    var id = nodeEl ? Number(nodeEl.getAttribute("data-node-id")) : null;

    // Shift+点 快捷：不依赖模式 —— 选中 A 后 Shift 点 B，直接出通路
    if (evt.shiftKey && id !== null &&
        typeof selectedNodeId !== "undefined" &&
        selectedNodeId !== null && selectedNodeId !== undefined &&
        selectedNodeId !== id) {
      evt.stopPropagation();
      evt.preventDefault();
      gvShiftRoute(selectedNodeId, id);
      return;
    }

    // 点亮模式：在空白/连线上按下 → 先记位置，等松手再决定。
    // 拖动画面（平移）必须保住点亮，只有"按下去没动就松手"才算取消。
    // 不拦事件 —— 平移和取消选中仍交给 editor.js。
    var onHandle = !!(evt.target.closest && evt.target.closest(".connect-handle"));
    if (gvMode === GV_MODE_REACH && id === null && !onHandle && evt.button === 0) {
      gvEmptyDown = { x: evt.clientX, y: evt.clientY };
      return;
    }

    if (gvMode !== GV_MODE_ROUTE) return;
    evt.stopPropagation();
    evt.preventDefault();
    if (id !== null) {
      if (gvPickingRoot) {
        gvSetRoot(id);
        setStatus("查通路：新起点已设定，请点终点块");
      } else {
        gvPickRouteTarget(id);
      }
    } else {
      gvExit();
      setStatus("已取消查通路");
    }
  }, true);

  // 松手时才判断"这是单击还是拖动"：位移小于 4px 才算单击空白 → 取消点亮
  document.addEventListener("mouseup", function (evt) {
    if (!gvEmptyDown) return;
    var dx = evt.clientX - gvEmptyDown.x;
    var dy = evt.clientY - gvEmptyDown.y;
    var moved = Math.sqrt(dx * dx + dy * dy);
    gvEmptyDown = null;
    if (gvMode === GV_MODE_REACH && moved < 4) {
      gvExit();
      if (typeof setStatus === "function") setStatus("已取消高亮");
    }
  }, true);
}

// ---------- Esc 退出（捕获阶段，优先于 editor.js 的同键处理）----------
document.addEventListener("keydown", function (evt) {
  if (evt.key !== "Escape") return;

  // 正在换起点 → 先只撤这一步，别把整个查通路也关掉
  if (gvPickingRoot) {
    evt.stopPropagation();
    evt.preventDefault();
    gvPickingRoot = false;
    gvHint = "起点 " + gvName(gvRootId) + "。请在画布上点一个终点块（Esc 取消）。";
    gvSyncUI();
    if (typeof setStatus === "function") setStatus("已取消换起点");
    return;
  }

  if (gvMode === null) return;
  evt.stopPropagation();
  evt.preventDefault();
  gvExit();
  if (typeof setStatus === "function") setStatus("已取消高亮");
}, true);

// ---------- 重绘后重贴高亮 + 视图变换跟随 ----------
function gvBindRepaint() {
  if (typeof MutationObserver !== "function") return;

  var nl = document.getElementById("nodes-layer");
  var cl = document.getElementById("connections-layer");

  // ① 内容重绘（拖节点 / 加删块）→ 重贴高亮 class 并同步光带几何
  var obs = new MutationObserver(function () { gvScheduleRefresh(); });
  if (nl) obs.observe(nl, { childList: true });
  if (cl) obs.observe(cl, { childList: true });

  // ② 视图平移 / 缩放 → 光带层必须跟着走，否则光会画在错的位置。
  // editor.js 的 applyZoom() 只处理它自己那 5 个图层（不含 flow-layer），
  // 这里**镜像**连线层的 transform —— 这样就不必去改 editor.js。
  var tobs = new MutationObserver(function () { gvSyncTransform(); });
  if (cl) tobs.observe(cl, { attributes: true, attributeFilter: ["transform"] });
  gvSyncTransform();
}

function gvSyncTransform() {
  var cl = document.getElementById("connections-layer");
  var fl = document.getElementById("flow-layer");
  if (!cl || !fl) return;
  var tf = cl.getAttribute("transform");
  if (tf === null) {
    fl.removeAttribute("transform");
  } else if (fl.getAttribute("transform") !== tf) {
    fl.setAttribute("transform", tf);
  }
}

// ---------- 初始化 ----------
(function gvInit() {
  function bind() {
    var bReach = document.getElementById("btn-reach");
    var bRoute = document.getElementById("btn-route");
    var bRepick = document.getElementById("btn-repick");
    var bReplay = document.getElementById("btn-replay");
    if (bReach) bReach.addEventListener("click", function (evt) { evt.preventDefault(); toggleReach(); });
    if (bRoute) bRoute.addEventListener("click", function (evt) { evt.preventDefault(); toggleRoute(); });
    if (bRepick) bRepick.addEventListener("click", function (evt) { evt.preventDefault(); gvBeginRepick(); });
    if (bReplay) bReplay.addEventListener("click", function (evt) {
      evt.preventDefault();
      gvReplayFlow();
      if (typeof setStatus === "function") setStatus("已重播流动");
    });
    gvBindCanvas();
    gvBindRepaint();
    gvSyncUI();
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind);
  } else {
    bind();
  }
})();
