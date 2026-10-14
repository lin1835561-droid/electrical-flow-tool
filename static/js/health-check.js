// 流程体检（phase3-update2-022）
// ============================================================
// 「A 类体检」= 只查**图纸自身的逻辑一致性**，不需要器件库数据。
//
// 为什么不做 B 类（器件绑定 / 器件是否存在 / 报警内容空缺）：
//   data/devices.json 目前是空数组、节点的 device_id 也全空。
//   拿一个空仓库去查「器件有没有绑」，结果是 10 个块全报错 ——
//   那不是人录错了，是还没到录入那一步。全红 = 等于没查。
//   详见 docs/ARCHIFY-可搬清单.md（B 类需先做「前提检查」再启用）。
//
// A 类规则清单（5 错误 + 2 提示）：
//   错误级：E1 悬空引用 · E2 孤立块 · E3 死胡同 · E4 不可达 · E5 回环无出口
//   提示级：W1 报警块无出线 · W2 同一条报警多处触发
//
// 本文件分两层：
//   ① 纯逻辑层 runHealthCheck(nodes) —— 不碰 DOM，可单独跑测试
//   ② UI 层（面板 DOM 在 index.html，样式在 style.css）
// ============================================================

// 结构节点：只描述流程走向，不承载器件（与 editor.js 的判定口径一致）
var HC_STRUCT_TYPES = { merge: 1, branch: 1, end: 1 };

var HC_SEVERITY_TEXT = { error: "错误", warn: "提示" };

// ---------- 工具 ----------
function hcText(v) {
  return (v === null || v === undefined) ? "" : String(v).trim();
}

function hcLabel(n) {
  return "#" + n.node_id + " " + (hcText(n.name) || "（未命名）");
}

function hcOwn(obj, key) {
  return Object.prototype.hasOwnProperty.call(obj, key);
}

// 取节点的出线。**保留「指向不存在的节点」的悬空边**，这是体检要抓的。
// 口径与 svg-render.js 的 deriveConnections 一致：outcomes 优先 + flow 兜底。
// 分支上的每条出线都算（同时开始），不能按类型收成一条。
// 区别只有一点：deriveConnections 会把悬空边丢掉（画不出来），体检必须留着。
function hcRawOutEdges(n) {
  var seen = {};
  var res = [];

  function push(actionType, targetId) {
    if (targetId === null || targetId === undefined) return;
    var key = actionType + ":" + targetId;
    if (seen[key]) return;
    seen[key] = true;
    res.push({ actionType: actionType, targetId: targetId });
  }

  if (n.type === "branch") {
    (n.outcomes || []).forEach(function (o) {
      if (!o) return;
      push("parallel", o.target_node);
    });
    var bf = (n.flow && typeof n.flow === "object") ? n.flow : {};
    push("parallel", bf.on_success_next_step);
    push("parallel", bf.on_fail_next_step);
    return res;
  }

  (n.outcomes || []).forEach(function (o) {
    if (!o) return;
    push(o.action_type || "on_success", o.target_node);
  });

  var f = (n.flow && typeof n.flow === "object") ? n.flow : {};
  push("on_success", f.on_success_next_step);
  push("on_fail", f.on_fail_next_step);

  return res;
}

// ============================================================
// 纯逻辑层：体检引擎
// 返回 { issues: [...], stats: {...} }
// issue = { rule, severity, nodeId, message, detail, nodeIds? }
// ============================================================
function runHealthCheck(list) {
  var nodes = (list || []).slice();
  var byId = {};
  nodes.forEach(function (n) { byId[n.node_id] = n; });

  var issues = [];

  // ---------- 0) 先把拓扑算出来 ----------
  var edges = [];      // 有效边（两端都存在，能被画出来的）
  var dangling = [];   // 悬空边（指向的节点不存在）
  nodes.forEach(function (n) {
    hcRawOutEdges(n).forEach(function (e) {
      if (hcOwn(byId, e.targetId)) {
        edges.push({ sourceId: n.node_id, targetId: e.targetId, actionType: e.actionType });
      } else {
        dangling.push({ sourceId: n.node_id, targetId: e.targetId, actionType: e.actionType });
      }
    });
  });

  var inDeg = {}, outDeg = {};
  nodes.forEach(function (n) { inDeg[n.node_id] = 0; outDeg[n.node_id] = 0; });
  edges.forEach(function (e) {
    outDeg[e.sourceId] += 1;
    inDeg[e.targetId] += 1;
  });

  // 邻接表（只走有效边）
  var adj = {};
  nodes.forEach(function (n) { adj[n.node_id] = []; });
  edges.forEach(function (e) { adj[e.sourceId].push(e.targetId); });

  // ---------- 0b) 强连通分量（SCC）：供 E4 去重、E5 判定「环有没有出口」共用 ----------
  // 节点数很少（几十个），直接算「两两能不能互相走到」即可，不必上 Tarjan。
  // reach[a][b] = 从 a 顺着有效边能走到 b（含 a 自己）
  var reach = {};
  nodes.forEach(function (n) {
    var s = {};
    var q = [n.node_id];
    s[n.node_id] = true;
    while (q.length) {
      var c = q.shift();
      (adj[c] || []).forEach(function (t) {
        if (!s[t]) { s[t] = true; q.push(t); }
      });
    }
    reach[n.node_id] = s;
  });

  // 把节点按「互相可达」分组 = 同一个 SCC。
  // 一个 SCC 就是一个环；它有没有出口 = 组内有没有一条出边指向组外。
  var inNoExitLoop = {};   // node_id → 它属于某个「无出口的环」
  var noExitLoops = [];    // [{ ids:[...] }] 逐个无出口的环（E5 用）
  var grouped = {};
  nodes.forEach(function (n) {
    var id = n.node_id;
    if (grouped[id]) return;
    var group = [];
    nodes.forEach(function (m) {
      var mid = m.node_id;
      if (reach[id][mid] && reach[mid][id]) { group.push(mid); grouped[mid] = true; }
    });

    // 真环判定：≥2 个节点互相可达天然成环；单节点必须自己连自己（自环）
    var cyclic = (group.length >= 2) || ((adj[id] || []).indexOf(id) >= 0);
    if (!cyclic) return;

    // 出口判定：组内任一节点有出边指向组外 → 走得出去，这是正常的（重试环就是这种）
    var inside = {};
    group.forEach(function (g) { inside[g] = true; });
    var hasExit = false;
    group.forEach(function (g) {
      (adj[g] || []).forEach(function (t) { if (!inside[t]) hasExit = true; });
    });
    if (hasExit) return;

    var ids = group.slice().sort(function (a, b) { return a - b; });
    ids.forEach(function (g) { inNoExitLoop[g] = true; });
    noExitLoops.push({ ids: ids });
  });

  // ============================================================
  // E1 悬空引用：出线指向一个已经不存在的块
  // ============================================================
  var hasDangling = {};   // 用于抑制「死胡同」的连带重复（见 E3）
  dangling.forEach(function (d) {
    var src = byId[d.sourceId];
    hasDangling[src.node_id] = true;
    issues.push({
      rule: "dangling",
      severity: "error",
      nodeId: src.node_id,
      message: hcLabel(src) + " 有一条出线指向的块已经不存在了",
      detail: "目标 #" + d.targetId + " 在图上找不到（" +
              (d.actionType === "on_fail" ? "失败" : (d.actionType === "parallel" ? "同时开始" : "成功")) + "路径）。" +
              "多半是之前删过那个块、但这条引用还留在数据里 —— 导出给 Agent 会变成一条走不通的线。"
    });
  });

  // ============================================================
  // E2 孤立节点：既没有来源、也没有去向，跟流程完全断开
  //     （必须放在「死胡同」之前判，否则孤立节点会被死胡同重复报一次）
  // ============================================================
  var isolated = {};
  nodes.forEach(function (n) {
    var id = n.node_id;
    if (inDeg[id] === 0 && outDeg[id] === 0) {
      isolated[id] = true;
      issues.push({
        rule: "isolated",
        severity: "error",
        nodeId: id,
        message: hcLabel(n) + " 跟流程完全断开（没有来源、也没有去向）",
        detail: "没有任何一条线连到它、它也没连出去。要么是刚建好还没接线，要么是接错了位置。"
      });
    }
  });

  // ============================================================
  // E3 死胡同：没有下一步，而且它不是「合理终点」
  //     合理终点有两类 —— ① 结束节点（End）；② 报警提示节点（默认停机，流程到此为止）
  // ============================================================
  nodes.forEach(function (n) {
    var id = n.node_id;
    if (outDeg[id] > 0) return;
    if (isolated[id]) return;                       // 已按「孤立」报过，不重复
    if (hasDangling[id]) return;                    // 出线全指向空处 → 已在 E1 报过，不重复
    if (n.type === "end") return;                   // 结束节点：本就该是尽头
    if (n.function === "alarm_notice") return;      // 报警提示：默认停机，见 W1 单独提醒

    issues.push({
      rule: "deadend",
      severity: "error",
      nodeId: id,
      message: hcLabel(n) + " 没有下一步（流程走到这里就断了）",
      detail: "它既不是「结束」节点，信号角色也不是「报警提示」，所以没有任何出线是异常的。" +
              "点「定位」找到它，补一条出线。"
    });
  });

  // ============================================================
  // E4 不可达：从起点顺着线怎么走都到不了
  //     起点 = 入度为 0 的节点。一个流程可以有多个并列起点（本例 #1 / #2 就是）。
  //     特判：整张图一个起点都没有（全是环）→ 不做逐节点判定，否则会全红。
  // ============================================================
  var starts = nodes
    .filter(function (n) { return inDeg[n.node_id] === 0; })
    .map(function (n) { return n.node_id; });

  if (nodes.length > 0 && starts.length === 0) {
    issues.push({
      rule: "no-start",
      severity: "error",
      nodeId: null,
      message: "整张图找不到起点（每个块都有入线，可能连成了闭环）",
      detail: "没有入口就没法判断哪些块能走到。请确认至少要有一个「入度为 0」的起始块" +
              "（比如上电/HMI 按钮那一步）。"
    });
  } else if (starts.length > 0) {
    var visited = {};
    var queue = starts.slice();
    starts.forEach(function (id) { visited[id] = true; });
    while (queue.length) {
      var cur = queue.shift();
      (adj[cur] || []).forEach(function (t) {
        if (!visited[t]) { visited[t] = true; queue.push(t); }
      });
    }
    nodes.forEach(function (n) {
      var id = n.node_id;
      if (visited[id]) return;
      if (inNoExitLoop[id]) return;    // 已由 E5 更精确地报过（封闭环），不重复说它「走不到」
      issues.push({
        rule: "unreachable",
        severity: "error",
        nodeId: id,
        message: hcLabel(n) + " 从起点怎么走都到不了",
        detail: "从起始块（#" + starts.join(" / #") + "）顺着线一路走，走不到它。" +
                "它可能被忘了接线，或者只跟一个走得到的块互相连成了孤岛。"
      });
    });
  }

  // ============================================================
  // E5 回环无出口：几个块连成了圈，但圈里没有任何一条路能走出去
  //     ⚠️ 必须与「重试环」区分 —— 失败回跳形成的环**是有出口的**
  //        （重试到上限后跳去报警 / 继续往下走），那是正常设计，绝不能报。
  //        判据就是这个 SCC 的所有出边是否都还落在 SCC 内部（= noExitLoops）。
  //     用户的图里 #14 失败 → #4 就是标准重试环：#14 还有一条「成功 → #15 报警」，
  //     出口存在，所以不报。
  // ============================================================
  noExitLoops.forEach(function (loop) {
    var ids = loop.ids;
    issues.push({
      rule: "no-exit-loop",
      severity: "error",
      nodeId: ids[0],
      nodeIds: ids,
      message: "有 " + ids.length + " 个块连成了闭环、而且没有出口：" +
               ids.map(function (i) { return "#" + i; }).join(" / "),
      detail: "从其中任何一个块出发，无论走「成功」还是「失败」，都只能在圈里打转，" +
              "永远到不了其他步骤 —— 机器会卡在重复动作里出不来。" +
              "如果这本来就是一个「重试」环，请给它留一条出口（例如重试到上限后跳到报警）。" +
              "如果这些块还压根没人连到它们（整块游离在流程外），那要先给它们接上入口。"
    });
  });

  // ============================================================
  // W1 报警块没有出线（提示级，不是错误）
  //     「报警 = 停机」是本工具目前的默认假设，所以上面 E3 放过了它。
  //     但如果你实际需要「报警 → 人工复位 → 回到某步」或「报警 → 自动回跳」，
  //     这个块就该有一条出线。两种情况都真实存在 → 只能提醒你确认，不能判对错。
  // ============================================================
  // 合并成一条：否则 7 个报警块会刷 7 行几乎相同的话，把提示变成噪音。
  var alarmNoNext = [];
  nodes.forEach(function (n) {
    var id = n.node_id;
    if (n.function !== "alarm_notice") return;
    if (isolated[id]) return;    // 孤立的报警块已在 E2 报过
    if (outDeg[id] > 0) return;
    alarmNoNext.push(id);
  });
  if (alarmNoNext.length > 0) {
    issues.push({
      rule: "alarm-no-next",
      severity: "warn",
      nodeId: alarmNoNext[0],
      nodeIds: alarmNoNext,
      message: "有 " + alarmNoNext.length + " 个报警块没有出线：" +
               alarmNoNext.map(function (i) { return "#" + i; }).join(" / "),
      detail: "按目前的默认约定「报警 = 停机、流程到此为止」，这是正常的（所以不算错误）。" +
              "但如果其中某些块实际需要停机后人工复位、或自动回跳到前面某一步，请给它补一条出线 —— " +
              "点下面的编号可以直接定位过去看。"
    });
  }

  // ============================================================
  // W2 同一条报警在多处触发（提示级）
  //     多个块填了同一句报警内容 = 同一条报警，Agent 会按内容合并。
  //     这个检查是帮你确认「这几处确实是一条报警」，不是报错。
  // ============================================================
  var tagGroups = {};
  nodes.forEach(function (n) {
    var tag = hcText((n.flow && n.flow.alarm_tag) || "");
    if (!tag) return;
    if (!tagGroups[tag]) tagGroups[tag] = [];
    tagGroups[tag].push(n);
  });
  Object.keys(tagGroups).forEach(function (tag) {
    var group = tagGroups[tag];
    if (group.length < 2) return;
    var ids = group.map(function (n) { return n.node_id; });
    issues.push({
      rule: "shared-alarm",
      severity: "warn",
      nodeId: ids[0],
      nodeIds: ids,
      message: "报警内容「" + tag + "」在 " + group.length + " 个块上触发：" +
               ids.map(function (i) { return "#" + i; }).join(" / "),
      detail: "这几处会被 Agent 按内容合并成同一条报警（不是几条）。" +
              "如果这是你要的（同一个故障、不同触发点），就不用改；如果它们其实是两回事，请把内容改得不一样。"
    });
  });

  // ---------- 排序：错误在前、提示在后；同级按 node_id ----------
  var order = { error: 0, warn: 1 };
  issues.sort(function (a, b) {
    var d = order[a.severity] - order[b.severity];
    if (d !== 0) return d;
    var ai = (a.nodeId === null || a.nodeId === undefined) ? -1 : a.nodeId;
    var bi = (b.nodeId === null || b.nodeId === undefined) ? -1 : b.nodeId;
    return ai - bi;
  });

  var stats = {
    nodeCount: nodes.length,
    edgeCount: edges.length,
    errorCount: issues.filter(function (i) { return i.severity === "error"; }).length,
    warnCount: issues.filter(function (i) { return i.severity === "warn"; }).length
  };

  return { issues: issues, stats: stats };
}

// ============================================================
// UI 层
// ============================================================
function healthPanelEl() {
  return document.getElementById("health-panel");
}

function isHealthPanelOpen() {
  var p = healthPanelEl();
  return !!(p && p.style.display === "flex");
}

function openHealthPanel() {
  var p = healthPanelEl();
  if (!p) return;
  p.style.display = "flex";
  runHealthPanel();
}

function closeHealthPanel() {
  var p = healthPanelEl();
  if (p) p.style.display = "none";
}

// 跑一次体检并渲染
function runHealthPanel() {
  var list = (typeof nodes !== "undefined" && nodes) ? nodes : [];
  var result = runHealthCheck(list);
  renderHealthResult(result);
}

function renderHealthResult(result) {
  var summaryEl = document.getElementById("health-summary");
  var listEl = document.getElementById("health-list");
  if (!summaryEl || !listEl) return;

  var s = result.stats;
  var issues = result.issues;

  // ---- 摘要行 ----
  if (issues.length === 0) {
    summaryEl.className = "health-summary health-summary-ok";
    summaryEl.textContent = "✓ 未发现问题 · 检查了 " + s.nodeCount + " 个块 / " + s.edgeCount + " 条连线";
  } else {
    summaryEl.className = "health-summary";
    var parts = [];
    if (s.errorCount > 0) parts.push('<b class="health-num health-num-error">' + s.errorCount + "</b> 个错误");
    if (s.warnCount > 0) parts.push('<b class="health-num health-num-warn">' + s.warnCount + "</b> 个提示");
    summaryEl.innerHTML = "发现 " + parts.join("、") +
      ' · 检查了 <b class="health-num">' + s.nodeCount + "</b> 个块 / <b class=\"health-num\">" +
      s.edgeCount + "</b> 条连线";
  }

  // ---- 列表 ----
  listEl.innerHTML = "";

  if (issues.length === 0) {
    var ok = document.createElement("div");
    ok.className = "health-empty";
    ok.textContent = "图纸自身的逻辑检查全部通过：没有断线、没有走不到的块、没有指向空处的连线。";
    listEl.appendChild(ok);
    return;
  }

  issues.forEach(function (it) {
    var row = document.createElement("div");
    row.className = "health-item health-item-" + it.severity;

    var badge = document.createElement("span");
    badge.className = "health-badge health-badge-" + it.severity;
    badge.textContent = HC_SEVERITY_TEXT[it.severity] || it.severity;
    row.appendChild(badge);

    var body = document.createElement("div");
    body.className = "health-body";

    var msg = document.createElement("div");
    msg.className = "health-msg";
    msg.textContent = it.message;
    body.appendChild(msg);

    var det = document.createElement("div");
    det.className = "health-detail";
    det.textContent = it.detail;
    body.appendChild(det);

    // 成组的问题（报警无出线 / 同报警多触发点）：把涉及的块号做成可点的编号
    if (it.nodeIds && it.nodeIds.length) {
      var chips = document.createElement("div");
      chips.className = "health-chips";
      it.nodeIds.forEach(function (nid) {
        var c = document.createElement("button");
        c.type = "button";
        c.className = "health-chip";
        c.textContent = "#" + nid;
        c.title = "定位到 #" + nid;
        c.addEventListener("click", function () { locateHealthNode(nid); });
        chips.appendChild(c);
      });
      body.appendChild(chips);
    }

    row.appendChild(body);

    // 单个节点的问题才给「定位」按钮；成组问题用上面的编号即可
    if ((!it.nodeIds || !it.nodeIds.length) && it.nodeId !== null && it.nodeId !== undefined) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "health-locate";
      btn.textContent = "定位";
      btn.addEventListener("click", function () { locateHealthNode(it.nodeId); });
      row.appendChild(btn);
    }

    listEl.appendChild(row);
  });
}

// 定位到某个块：关面板 → 选中它 → 视图移到画布中央
function locateHealthNode(id) {
  var n = (typeof findNode === "function") ? findNode(id) : null;
  if (!n) {
    if (typeof showToast === "function") showToast("找不到 #" + id + "，图可能已变化，请重新检查。", "error");
    return;
  }
  closeHealthPanel();

  if (typeof selectNode === "function") selectNode(id);

  // 把该块移到可视区正中。
  // ⚠️ 不能用 svg.clientHeight —— 画布 SVG 的高度是「按内容撑开」的（本例 1890px），
  //    远大于可见视口（约 724px）。拿它的一半当中心，会把块定位到屏幕外面去。
  //    正确口径 = 滚动容器 .canvas-container 的**可见区域**（editor.js 自己也这么算视口）。
  try {
    var svg = document.getElementById("main-svg");
    var cont = document.querySelector(".canvas-container");
    if (!svg || !cont) return;

    cont.scrollTop = 0;      // 先归零滚动，保证下面取到的 rect 是确定值
    cont.scrollLeft = 0;

    var cr = cont.getBoundingClientRect();   // 可见视口
    var sr = svg.getBoundingClientRect();    // SVG 原点在屏幕上的位置
    var z = (typeof zoom === "number") ? zoom : 1;

    // 目标：让节点中心落在「可见视口」的正中
    panX = (cr.left + cr.width / 2) - sr.left - (n.x + NODE_W / 2) * z;
    panY = (cr.top + cr.height / 2) - sr.top - (n.y + NODE_H / 2) * z;

    if (typeof applyZoom === "function") applyZoom();
    if (typeof updateCanvasSize === "function") updateCanvasSize();
    if (typeof setStatus === "function") setStatus("已定位到 #" + id + " " + (n.name || ""));
  } catch (e) {
    // 定位失败不影响「已选中」，静默即可
  }
}

// 打开时按 Esc 关闭、点遮罩空白处关闭
(function bindHealthPanel() {
  function bind() {
    var panel = healthPanelEl();
    if (panel) {
      panel.addEventListener("mousedown", function (evt) {
        if (evt.target === panel) closeHealthPanel();   // 只认「点遮罩本身」
      });
    }
    document.addEventListener("keydown", function (evt) {
      if (evt.key === "Escape" && isHealthPanelOpen()) closeHealthPanel();
    });
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind);
  } else {
    bind();
  }
})();
