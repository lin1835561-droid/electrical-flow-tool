// SVG 渲染引擎（phase3-003 建立 / phase3-004 扩展连线）
// 职责：网格底纹、按类型绘制节点图形、连线绘制、清空画布、全量重绘。
// 依赖：index.html 中的四个图层 grid / connections / nodes / selection。

const SVG_NS = "http://www.w3.org/2000/svg";

const NODE_W = 160;   // 节点宽
const NODE_H = 50;    // 节点高
const GRID_SIZE = 20; // 网格步长

// 连线样式常量（phase3-004）
// v1.4：成功路径由灰色改为绿色 —— decision 一条入线两条出线，必须一眼分得清走的是哪条。
const CONN_COLOR_SUCCESS = "#4caf50"; // 成功路径：绿色实线
const CONN_COLOR_FAIL = "#ff6b6b";    // 失败路径：红色虚线

// 创建 SVG 元素并批量设置属性
function svgEl(tag, attrs) {
  const el = document.createElementNS(SVG_NS, tag);
  if (attrs) {
    Object.keys(attrs).forEach(function (k) { el.setAttribute(k, attrs[k]); });
  }
  return el;
}

function layer(id) {
  return document.getElementById(id);
}

// 画布上的「本步时长」。没填就不画。单位在文件里是毫秒，这里换成秒给人看。
function durationBadgeText(node) {
  const flow = node && node.flow;
  const ms = flow && flow.duration_ms;
  if (typeof ms !== "number" || !isFinite(ms) || ms <= 0) return "";
  return (Math.round(ms) / 1000) + "秒";
}

// 绘制 20x20 网格底纹（pattern + 覆盖整块的 rect）
function drawGrid(svgElement, width, height) {
  const g = layer("grid-layer");
  if (!g) return;
  g.innerHTML = "";

  const defs = svgEl("defs");
  const pattern = svgEl("pattern", {
    id: "grid-pattern",
    width: GRID_SIZE,
    height: GRID_SIZE,
    patternUnits: "userSpaceOnUse"
  });
  pattern.appendChild(svgEl("path", {
    d: "M " + GRID_SIZE + " 0 L 0 0 0 " + GRID_SIZE,
    fill: "none",
    stroke: "#383838",
    "stroke-width": 1
  }));
  defs.appendChild(pattern);
  g.appendChild(defs);

  g.appendChild(svgEl("rect", {
    x: 0, y: 0,
    width: width || 2000,
    height: height || 2000,
    fill: "url(#grid-pattern)"
  }));
}

// 按类型绘制一个节点，返回该 <g> 的引用（图形画在局部坐标 0,0 起）
function drawNode(parentGroup, nodeId, x, y, w, h, type, isSelected) {
  const g = svgEl("g", {
    class: "node node-" + type + (isSelected ? " selected" : ""),
    "data-node-id": nodeId,
    "data-node-type": type,
    transform: "translate(" + x + ", " + y + ")"
  });

  let shape;
  switch (type) {
    case "decision": // 菱形：条件判断框（v1.4 新增；菱形从 merge 让给 decision）
      shape = svgEl("polygon", {
        class: "node-shape",
        points: (w / 2) + ",0 " + w + "," + (h / 2) + " " + (w / 2) + "," + h + " 0," + (h / 2)
      });
      break;
    case "merge": // 圆角矩形：多路汇合（v1.4 由菱形改为圆角矩形，与 step 的直角区分）
      shape = svgEl("rect", {
        class: "node-shape",
        x: 0, y: 0, width: w, height: h, rx: 14
      });
      break;
    case "branch": // 右向小三角：分支（v1.4 由梯形改为三角，指向出线方向）
      shape = svgEl("polygon", {
        class: "node-shape",
        points: "0,0 " + w + "," + (h / 2) + " 0," + h
      });
      break;
    case "end": // 实心矩形
      shape = svgEl("rect", {
        class: "node-shape",
        x: 0, y: 0, width: w, height: h, rx: 2
      });
      break;
    case "step":
    default: // 圆角矩形
      shape = svgEl("rect", {
        class: "node-shape",
        x: 0, y: 0, width: w, height: h, rx: 4
      });
      break;
  }
  g.appendChild(shape);

  // 文字标签（内容由 renderAll 填入）
  g.appendChild(svgEl("text", {
    class: "node-label",
    x: w / 2,
    y: h / 2
  }));

  if (parentGroup) parentGroup.appendChild(g);
  return g;
}

// ---------------------------------------------------------------- 连线（phase3-004）

// 箭头 marker 只建一次，挂在 svg 根上（connections-layer 每帧会被清空）
function ensureMarkerDefs() {
  const svg = document.getElementById("main-svg");
  if (!svg) return;
  if (svg.querySelector("#connection-markers")) return;

  const defs = svgEl("defs", { id: "connection-markers" });
  [
    { id: "conn-arrow-success", color: CONN_COLOR_SUCCESS },
    { id: "conn-arrow-fail", color: CONN_COLOR_FAIL }
  ].forEach(function (spec) {
    const marker = svgEl("marker", {
      id: spec.id,
      viewBox: "0 0 10 10",
      refX: 9,
      refY: 5,
      markerWidth: 7,
      markerHeight: 7,
      markerUnits: "strokeWidth",
      orient: "auto"
    });
    marker.appendChild(svgEl("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: spec.color }));
    defs.appendChild(marker);
  });

  svg.insertBefore(defs, svg.firstChild);
}

// 起点：源节点右侧中心
function connectionStart(node) {
  return { x: node.x + NODE_W, y: node.y + NODE_H / 2 };
}

// 终点：merge/end 从顶部中心入线，其余从左侧中心入线
function connectionEnd(node) {
  if (node.type === "merge" || node.type === "end") {
    return { x: node.x + NODE_W / 2, y: node.y };
  }
  return { x: node.x, y: node.y + NODE_H / 2 };
}

// 连线几何：返回 { x1, y1, x2, y2, midX, midY, d }
function connectionGeometry(sourceNode, targetNode) {
  const s = connectionStart(sourceNode);
  const e = connectionEnd(targetNode);
  const dx = Math.max(40, Math.abs(e.x - s.x) * 0.5);
  return {
    x1: s.x, y1: s.y,
    x2: e.x, y2: e.y,
    midX: (s.x + e.x) / 2,
    midY: (s.y + e.y) / 2,
    d: "M " + s.x + " " + s.y +
       " C " + (s.x + dx) + " " + s.y +
       ", " + (e.x - dx) + " " + e.y +
       ", " + e.x + " " + e.y
  };
}

// 绘制一条连线，返回 <g class="connection">（内含命中区 + 线 + 箭头 + 标签）
// conn = { actionType: 'on_success'|'on_fail', sourceId, targetId }
// sourceNode / targetNode 可省略，省略时由调用方保证 conn 上已挂载
function drawConnection(conn, sourceNode, targetNode) {
  const src = sourceNode || conn.sourceNode;
  const tgt = targetNode || conn.targetNode;
  const actionType = conn.actionType || "on_success";
  const isFail = actionType === "on_fail";
  const isParallel = actionType === "parallel";

  const g = svgEl("g", {
    class: "connection connection-" + actionType + (conn.selected ? " selected" : ""),
    "data-source-id": conn.sourceId,
    "data-target-id": conn.targetId,
    "data-action-type": actionType
  });

  if (!src || !tgt) return g;

  const geo = connectionGeometry(src, tgt);
  const color = isFail ? CONN_COLOR_FAIL : CONN_COLOR_SUCCESS;
  const markerEnd = isFail ? "url(#conn-arrow-fail)" : "url(#conn-arrow-success)";

  // 加宽的透明命中区，便于点击选中连线
  g.appendChild(svgEl("path", {
    class: "connection-hit",
    d: geo.d,
    fill: "none",
    stroke: "transparent",
    "stroke-width": 12
  }));

  g.appendChild(svgEl("path", {
    class: "connection-path",
    d: geo.d,
    fill: "none",
    stroke: color,
    "stroke-width": 1.5,
    "stroke-dasharray": isFail ? "6 4" : "",
    "marker-end": markerEnd
  }));

  const label = svgEl("text", {
    class: "connection-label",
    x: geo.midX,
    y: geo.midY - 8,
    fill: color,
    "text-anchor": "middle"
  });
  label.textContent = isFail ? "✗失败" : (isParallel ? "同时" : "✓成功");
  g.appendChild(label);

  return g;
}

// 从节点的 outcomes 推导连线列表（目标节点不存在的线不画，作为级联清理兜底）
// outcomes 优先，flow 只补 outcomes 里还没有的那条。
// 同一条线按「类型 + 目标」去重，这样分支上多条同时开始的线都会画出来。
function deriveConnections(nodes) {
  const byId = {};
  (nodes || []).forEach(function (n) { byId[n.node_id] = n; });

  const out = [];
  (nodes || []).forEach(function (n) {
    const seen = {};

    function push(actionType, targetId) {
      if (targetId === null || targetId === undefined) return;
      const tgt = byId[targetId];
      if (!tgt) return;
      const key = actionType + ":" + targetId;
      if (seen[key]) return;
      seen[key] = true;
      out.push({
        actionType: actionType,
        sourceId: n.node_id,
        targetId: targetId,
        sourceNode: n,
        targetNode: tgt
      });
    }

    if (n.type === "branch") {
      (n.outcomes || []).forEach(function (o) {
        if (!o) return;
        push("parallel", o.target_node);
      });
      const f = (n.flow && typeof n.flow === "object") ? n.flow : null;
      if (f) {
        push("parallel", f.on_success_next_step);
        push("parallel", f.on_fail_next_step);
      }
      return;
    }

    (n.outcomes || []).forEach(function (o) {
      if (!o) return;
      push(o.action_type || "on_success", o.target_node);
    });

    const f = (n.flow && typeof n.flow === "object") ? n.flow : null;
    if (f) {
      push("on_success", f.on_success_next_step);
      push("on_fail", f.on_fail_next_step);
    }
  });
  return out;
}

function sameConnection(selected, conn) {
  if (!selected || !conn) return false;
  if (Number(selected.sourceId) !== Number(conn.sourceId)) return false;
  if ((selected.actionType || "") !== (conn.actionType || "")) return false;
  if (selected.targetId === null || selected.targetId === undefined || selected.targetId === "") return false;
  return Number(selected.targetId) === Number(conn.targetId);
}

// 只重绘连线层（拖动节点时跟随用，不动节点层与选中层）
function redrawConnections(nodes, selectedConnection) {
  const connLayer = layer("connections-layer");
  if (!connLayer) return;
  connLayer.innerHTML = "";

  const selected = selectedConnection || null;
  deriveConnections(nodes).forEach(function (c) {
    if (sameConnection(selected, c)) c.selected = true;
    connLayer.appendChild(drawConnection(c));
  });
}

// 清空四个图层（phase3-update2-006：新增 drag-layer 拖拽预览线图层）
function clearCanvas() {
  ["grid-layer", "connections-layer", "drag-layer", "nodes-layer", "selection-layer"].forEach(function (id) {
    const g = layer(id);
    if (g) g.innerHTML = "";
  });
}

// 全量重绘：grid → connections → nodes → selection
// connections 传 null/undefined 时，自动从 nodes 的 outcomes 推导
function renderAll(nodes, connections, selectedId, selectedConnection) {
  const svg = document.getElementById("main-svg");
  if (!svg) return;

  const width = svg.clientWidth || (svg.parentElement && svg.parentElement.clientWidth) || 2000;
  const height = svg.clientHeight || (svg.parentElement && svg.parentElement.clientHeight) || 2000;

  clearCanvas();
  ensureMarkerDefs();
  drawGrid(svg, width, height);

  const selected = selectedConnection || null;
  const conns = connections || deriveConnections(nodes);
  const connLayer = layer("connections-layer");
  conns.forEach(function (c) {
    if (sameConnection(selected, c)) c.selected = true;
    if (connLayer) connLayer.appendChild(drawConnection(c));
  });

  const nodeLayer = layer("nodes-layer");
  (nodes || []).forEach(function (n) {
    const g = drawNode(nodeLayer, n.node_id, n.x, n.y, NODE_W, NODE_H, n.type, n.node_id === selectedId);
    const label = g.querySelector(".node-label");
    const badge = durationBadgeText(n);
    if (label) {
      label.textContent = n.name || "";
      if (badge) label.setAttribute("y", String(NODE_H / 2 - 7));
    }
    if (badge) {
      const sub = svgEl("text", {
        class: "node-duration",
        x: NODE_W / 2,
        y: NODE_H - 8
      });
      sub.textContent = badge;
      g.appendChild(sub);
    }
  });

  if (selectedId !== null && selectedId !== undefined) {
    const sel = (nodes || []).filter(function (n) { return n.node_id === selectedId; })[0];
    const selLayer = layer("selection-layer");
    if (sel && selLayer) {
      selLayer.appendChild(svgEl("rect", {
        class: "selection-outline",
        x: sel.x - 4,
        y: sel.y - 4,
        width: NODE_W + 8,
        height: NODE_H + 8,
        rx: 6
      }));
    }
  }
}
