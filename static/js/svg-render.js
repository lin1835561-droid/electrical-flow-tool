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

function stepBadgeText(node) {
  if (!node || node.node_id === undefined || node.node_id === null || node.node_id === "") return "";
  return "#" + node.node_id;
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

// T027：入线从哪条边进。
// merge / end 原本固定从顶部进 —— 一条线没问题；但一个汇合块常有 4~6 条入线，
// 全挤在顶边，源在块下方的还得先拱到上面再折回来，糊成一串"山丘"。
// 现在按来源方位分边：源明显在目标下方 → 走底边；其余仍走顶边（汇合语义 + 容量大）。
function connectionSide(sourceNode, targetNode) {
  if (!sourceNode || !targetNode) return "left";
  if (targetNode.type !== "merge" && targetNode.type !== "end") return "left";
  const sy = sourceNode.y + NODE_H / 2;
  const cy = targetNode.y + NODE_H / 2;
  return sy > cy + 24 ? "bottom" : "top";
}

// 终点：merge/end 从顶边（或底边）入线，其余从左侧入线。
// 同一个目标、同一条边的多条入线，落点沿边**分开排**，不再全部扎在中点 ——
// 否则（实测 #17 有 6 条入线）越靠近块线越叠，根本看不出哪条是哪条。
// conn 上带的 inSide / inIndex / inCount 由 assignInSlots 统一分配。
function connectionEnd(node, conn) {
  const side = (conn && conn.inSide) ||
               ((node.type === "merge" || node.type === "end") ? "top" : "left");
  const count = conn && typeof conn.inCount === "number" ? conn.inCount : 1;
  const idx = conn && typeof conn.inIndex === "number" ? conn.inIndex : 0;

  if (count <= 1) {
    if (side === "top") return { x: node.x + NODE_W / 2, y: node.y, side: side };
    if (side === "bottom") return { x: node.x + NODE_W / 2, y: node.y + NODE_H, side: side };
    return { x: node.x, y: node.y + NODE_H / 2, side: side };
  }

  if (side === "top" || side === "bottom") {
    // 两侧各留 26px，落点不贴到圆角上；条数越多间距越密，但至少能分开
    const usable = Math.max(24, NODE_W - 52);
    const gap = usable / (count - 1);
    const x0 = node.x + NODE_W / 2 - usable / 2;
    return {
      x: x0 + gap * idx,
      y: side === "top" ? node.y : node.y + NODE_H,
      side: side
    };
  }

  // 普通块的多条入线沿左边上下分开（上下各留 12px）
  const usableY = Math.max(12, NODE_H - 24);
  const gapY = usableY / (count - 1);
  const y0 = node.y + NODE_H / 2 - usableY / 2;
  return { x: node.x, y: y0 + gapY * idx, side: side };
}

// 连线几何：返回 { x1, y1, x2, y2, midX, midY, d }
function connectionGeometry(sourceNode, targetNode, conn) {
  const s = connectionStart(sourceNode);
  const e = connectionEnd(targetNode, conn);
  const dx = Math.max(40, Math.abs(e.x - s.x) * 0.5);

  let d;
  if (e.side === "top" || e.side === "bottom") {
    // 从顶边进 → 末端垂直扎下去；从底边进 → 垂直顶上来。
    // 控制点放在终点正上/正下方，箭头方向才跟"进入"方向一致。
    const dy = Math.max(40, Math.abs(e.y - s.y) * 0.5);
    const cy = e.side === "top" ? e.y - dy : e.y + dy;
    d = "M " + s.x + " " + s.y +
        " C " + (s.x + dx) + " " + s.y +
        ", " + e.x + " " + cy +
        ", " + e.x + " " + e.y;
  } else {
    d = "M " + s.x + " " + s.y +
        " C " + (s.x + dx) + " " + s.y +
        ", " + (e.x - dx) + " " + e.y +
        ", " + e.x + " " + e.y;
  }

  return {
    x1: s.x, y1: s.y,
    x2: e.x, y2: e.y,
    midX: (s.x + e.x) / 2,
    midY: (s.y + e.y) / 2,
    d: d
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

  const geo = connectionGeometry(src, tgt, conn);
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

  assignInSlots(out);
  return out;
}

// T027：给「同一个目标、同一条边」的多条入线分配不同的落点槽位。
// 规则：按来源块的 y 从小到大排序（上面的源拿左边的落点），
// 这样曲线不会互相跨——上面的线走左上，下面的线走右下，天然不交叉。
// 槽位只是内存里的临时字段（inSide / inIndex / inCount），绝不写回数据。
function assignInSlots(conns) {
  const groups = {};
  (conns || []).forEach(function (c) {
    if (c.targetId === null || c.targetId === undefined) return;
    const side = connectionSide(c.sourceNode, c.targetNode);
    const k = String(c.targetId) + "|" + side;
    if (!groups[k]) groups[k] = [];
    groups[k].push(c);
  });

  Object.keys(groups).forEach(function (k) {
    const list = groups[k];
    const side = k.split("|")[1];
    list.sort(function (a, b) {
      const ay = a.sourceNode ? a.sourceNode.y : 0;
      const by = b.sourceNode ? b.sourceNode.y : 0;
      if (ay !== by) return ay - by;
      const ax = a.sourceNode ? a.sourceNode.x : 0;
      const bx = b.sourceNode ? b.sourceNode.x : 0;
      return ax - bx;
    });
    list.forEach(function (c, i) {
      c.inSide = side;
      c.inIndex = i;
      c.inCount = list.length;
    });
  });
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
    const stepNo = stepBadgeText(n);
    if (stepNo) {
      const no = svgEl("text", {
        class: "node-step-no",
        x: 8,
        y: 12
      });
      no.textContent = stepNo;
      g.appendChild(no);
    }
    if (label) {
      label.textContent = n.name || "";
      label.setAttribute("y", String(badge ? 27 : 32));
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
