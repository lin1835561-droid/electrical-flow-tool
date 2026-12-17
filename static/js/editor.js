// 核心编辑器逻辑（phase3-003 建立 / phase3-004 扩展连线）
// 拖入新建 / 画布内拖动 / 选中 / 删除 / 属性面板保存 / 节点连线，全部通过 AJAX 与 /api/nodes 同步。

// ====== 全局状态 ======
let nodes = [];            // 画布节点 {node_id, x, y, type, name, notes, outcomes, flow}
let selectedNodeId = null;
let nextId = 1;            // 前端临时序号（持久化 ID 由后端生成）
let dragState = null;      // {kind:'create', type} | {kind:'move', nodeId, offsetX, offsetY, moved}
let zoom = 1;
let panX = 0;              // 画布平移，屏幕像素。图层是 translate(pan) scale(zoom)，内容位置 = 逻辑坐标 × zoom + pan
let panY = 0;
let panState = null;       // 平移拖动中 {startX, startY, panX, panY}
// T027：中键（滚轮按下）拖画面。独立于 panState —— 它可以在"左键正拖着线"时同时按着，
// 两只手不打架；左键那条状态机完全不用知道它的存在。
let middlePan = null;      // {startX, startY, panX, panY}

// 连线相关状态（phase3-004）
let connectionMode = false;      // 是否处于连线模式中（属性面板按钮的备选入口）
let connectionSourceId = null;   // 连线的源节点 ID
let pendingTargetId = null;      // 已点击、等待选择类型的目标节点 ID
let selectedConnection = null;   // {sourceId, actionType, targetId} 当前选中的连线

// phase3-update2-006：'+' 手柄改为「按住 → 拉线 → 拖到目标块 → 松手」
let dragConn = null;             // {sourceId, curX, curY, hoverTargetId} 拖拽连线进行中的状态

const ZOOM_MIN = 0.5;
const ZOOM_MAX = 2;
const ZOOM_STEP = 0.1;
// T026 拖线到边缘自动平移：指针进到画布边缘多少像素内开始推、最贴边时推多快
// T027：原本 44px 触发区 + 0 起步速度太"闷" —— 指针离边还有一点时几乎不动，
// 一贴死又猛窜，观感像卡顿。改成「88px 就起步、进去就有速度、靠边再加速」，
// 并且速度本身走平滑过渡（见 edgePanTick），起步和收尾都不再硬拐弯。
const EDGE_PAN_ZONE = 88;
const EDGE_PAN_MAX_PX_SEC = 1400;
const EDGE_PAN_MIN_PX_SEC = 180;   // 刚踏进触发区的速度：不为 0，否则看着像没反应
const EDGE_PAN_EASE_MS = 90;       // 起步 / 加速的时间常数（越大越"绵"）
const EDGE_PAN_STOP_MS = 22;       // 离开边缘后的收尾常数：要短 ——
                                   // 拖线是为了把线落到某个块上，滑行太长会"过站"，落点就不准了。
const SNAP = 20;           // 吸附网格步长

const TYPE_NAMES = { step: "步骤", merge: "汇合", branch: "分支", end: "结束", decision: "判断" };
const ACTION_NAMES = { on_success: "成功", on_fail: "失败", parallel: "同时" };
// 导出文件的版本号。不要抄工程文件里的旧号（曾经一直停在 1.6）。
const SCHEMA_VERSION = "1.18";

// ====== 工具函数 ======
function findNode(id) {
  return nodes.filter(function (n) { return n.node_id === id; })[0] || null;
}

function snap(v) {
  return Math.round(v / SNAP) * SNAP;
}

// ====== 画布坐标（v1.4 的 node.canvas）======
// 后端那个 canvas 子对象只干一件事：让工程文件记住「节点摆在画布哪儿」，刷新 / 重新打开时
// 原样还原。它不属于电气契约，下游 Agent 读节点时应忽略（docs/SCHEMA.md §2）。
// 前端内存里统一用扁平的 n.x / n.y，只在读接口和写接口这两处做一次转换。
function coordFromCanvas(src, axis) {
  const c = (src && typeof src.canvas === "object" && src.canvas) ? src.canvas : null;
  const v = c ? c[axis] : undefined;
  return (typeof v === "number" && isFinite(v)) ? Math.round(v) : null;
}

// 反向：把内存里的 x / y 组装成写回后端的 canvas；缺值写 null（= 从未定位过）
function canvasPayload(n) {
  const hasX = !!(n && typeof n.x === "number" && isFinite(n.x));
  const hasY = !!(n && typeof n.y === "number" && isFinite(n.y));
  return { x: hasX ? Math.round(n.x) : null, y: hasY ? Math.round(n.y) : null };
}

// 没有坐标的节点（旧数据 / 刚建就关页面 / 坐标非法被后端清成 null）按网格补位。
// 补位要避开已被占用的格子，否则会跟用户摆好的节点叠在一起。
const GRID_ORIGIN_X = 80;
const GRID_ORIGIN_Y = 60;
const GRID_GAP_X = 220;
const GRID_GAP_Y = 90;
const GRID_COLS = 3;

function gridPos(slot) {
  return {
    x: GRID_ORIGIN_X + (slot % GRID_COLS) * GRID_GAP_X,
    y: GRID_ORIGIN_Y + Math.floor(slot / GRID_COLS) * GRID_GAP_Y
  };
}

function assignAutoLayout(list) {
  const used = Object.create(null);
  // 第一趟：认领已有坐标；两个节点刚好落在同一格时，后到的让位重排
  list.forEach(function (n) {
    if (typeof n.x === "number" && typeof n.y === "number") {
      const key = n.x + "," + n.y;
      if (!used[key]) { used[key] = true; return; }
      n.x = null;
      n.y = null;
    }
  });
  // 第二趟：没坐标的依次往后找第一个空位（网格无限延伸，一定能找到）
  let slot = 0;
  list.forEach(function (n) {
    if (typeof n.x === "number" && typeof n.y === "number") return;
    let pos = gridPos(slot++);
    while (used[pos.x + "," + pos.y]) pos = gridPos(slot++);
    n.x = pos.x;
    n.y = pos.y;
    used[pos.x + "," + pos.y] = true;
  });
  return list;
}

// 客户端坐标 → SVG 内容坐标（考虑平移 + 缩放）
// 屏幕偏移先减去平移量（CSS 像素），再除以缩放倍率 → 逻辑坐标
function nextPan(startPan, deltaClient) {
  return startPan + deltaClient;
}

function svgPoint(evt) {
  const svg = document.getElementById("main-svg");
  const r = svg.getBoundingClientRect();
  return {
    x: (evt.clientX - r.left - panX) / zoom,
    y: (evt.clientY - r.top - panY) / zoom
  };
}

function nextNodeName(type) {
  const count = nodes.filter(function (n) { return n.type === type; }).length + 1;
  return (TYPE_NAMES[type] || type) + count;
}

let statusMessage = "";

function setStatus(msg) {
  statusMessage = msg || "";
  syncStatus();
}

function syncStatus() {
  const sel = (selectedNodeId === null || selectedNodeId === undefined) ? "无" : ("#" + selectedNodeId);
  let text = "选中节点: " + sel + " | 总节点数: " + nodes.length + " | Zoom: " + Math.round(zoom * 100) + "%";
  if (panX !== 0 || panY !== 0) {
    text += " | 平移: " + Math.round(panX) + ", " + Math.round(panY);
  }
  if (statusMessage) text += "  |  " + statusMessage;
  const el = document.getElementById("status-bar");
  if (el) el.textContent = text;
}

// ====== 轻量提示浮层（T014 重构）======
// 底部状态栏不适合承载「错误 / 需要你注意」这类信息 —— 它会被下一句状态覆盖掉，
// 而且位置离视线远。这里补一个几秒后自动消失的浮层，用来做「拒绝操作」和「已生效」的反馈。
// kind: "error" | "ok" | "info"（默认 info）
function showToast(msg, kind) {
  const host = document.getElementById("toast-host");
  if (!host || !msg) return;
  const t = document.createElement("div");
  t.className = "toast toast-" + (kind || "info");
  t.textContent = msg;
  host.appendChild(t);
  // 下一帧再加 show 类，保证 transition 生效（同一帧增删类不会触发过渡）
  requestAnimationFrame(function () { t.classList.add("toast-show"); });
  setTimeout(function () {
    t.classList.remove("toast-show");
    setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 260);
  }, 3200);
}

// phase3-update2-007：视图复位 —— 缩放回 100%、平移归零
function resetView() {
  zoom = 1;
  panX = 0;
  panY = 0;
  panState = null;
  const cont = document.querySelector(".canvas-container");
  if (cont) { cont.scrollLeft = 0; cont.scrollTop = 0; }
  applyZoom();
  setStatus("视图已复位");
}

// ====== 画布尺寸：按节点范围撑高，让滚轮能原生翻动 ======
// 早前 CSS 是 height:100%，SVG 被钉死在容器高度上，流程图画长了也出不来滚动条。
//
// 【坐标模型】避免 pan 与 scroll 双重偏移，只保留一套真相：
//   逻辑坐标 --(×zoom，再 +pan)--> 图层内的位置 --(SVG 自身被滚动)--> 屏幕
// pan 存在**图层 transform** 里，scroll 是浏览器原生滚动，两者不是叠加关系：
// 图层把内容推到 SVG 内的某个位置，浏览器再把「整个 SVG」在容器里滚动。
// 所以：拖拽平移 → 改 pan（画面在 SVG 内移动）；滚轮翻页 → 改 scroll（SVG 在容器内滚动）。
// 作用于不同环节，可并存而不互相换算。
const CANVAS_PAD = 240;          // 四周留白，避免节点贴着边缘

// 计算 SVG 应有的高度：至少铺满可视区，内容更高时撑开（产生原生滚动条）
function computeCanvasHeight() {
  const cont = document.querySelector(".canvas-container");
  const viewH = cont ? cont.clientHeight : 800;

  let minY = Infinity, maxY = -Infinity;
  nodes.forEach(function (n) {
    minY = Math.min(minY, n.y);
    maxY = Math.max(maxY, n.y + NODE_H);
  });
  if (!isFinite(minY)) { minY = 0; maxY = NODE_H; }

  // 逻辑范围 → 屏幕像素范围（叠加 pan 与 zoom）
  const top = minY * zoom + panY;
  const bottom = maxY * zoom + panY;
  const contentSpan = bottom - top;

  // 判定「是否溢出」只看内容本身跨度，不把留白算进去：
  // 否则 6 个节点（跨 140px）加 480px 留白 = 620 > 579，判定为溢出并给出多余滚动条。
  if (contentSpan <= viewH) return viewH;

  // 内容确实超出可视区 → 撑高到能容纳「内容跨度 + 上下留白」，保证滚动有余量
  // top 可能为负（pan 把内容推到上方），再补足这段需要能滚动到的距离
  return Math.max(viewH, contentSpan + CANVAS_PAD * 2 + Math.max(0, -top));
}

// 写入 SVG 尺寸；宽度固定铺满容器（宽度方向暂不撑开，靠平移/缩放看横向内容）
function updateCanvasSize() {
  const svg = document.getElementById("main-svg");
  if (!svg) return;
  const cont = document.querySelector(".canvas-container");
  const viewW = cont ? cont.clientWidth : 1200;
  svg.style.width = Math.max(viewW, 1) + "px";
  svg.style.height = computeCanvasHeight() + "px";
  applyZoom();
}

// ====== 渲染 ======
function render() {
  renderAll(nodes, null, selectedNodeId, selectedConnection);
  updateCanvasSize();
  showConnectButton(selectedNodeId);
  syncStatus();
  refreshProperties();
  // phase3-update2-018：refreshConnectionsList() 已删除（出线列表从面板移除）
  // phase3-update2-006：render() 会重建 nodes-layer 与 drag-layer，
  // 拖拽进行中必须重画预览线并恢复高亮，否则线会凭空消失
  if (dragConn) {
    drawDragLine();
    const g = dragConn.hoverTargetId !== null
      ? document.querySelector('#nodes-layer .node[data-node-id="' + dragConn.hoverTargetId + '"]')
      : null;
    if (g) g.classList.add("drop-hover");
  }
}

// 视图变换：translate(pan) scale(zoom)。先缩放再平移，pan 是屏幕像素。
// 拖动画布时 pan 跟着鼠标加减，内容才跟手。
function applyZoom() {
  const tf = "translate(" + panX + ", " + panY + ") scale(" + zoom + ")";
  ["grid-layer", "connections-layer", "drag-layer", "nodes-layer", "selection-layer"].forEach(function (id) {
    const g = document.getElementById(id);
    if (g) g.setAttribute("transform", tf);
  });
  syncStatus();
}

// 拖拽中的轻量更新（只挪位置，不重绘全画布）
function moveNodeVisual(n) {
  const g = document.querySelector('#nodes-layer .node[data-node-id="' + n.node_id + '"]');
  if (g) g.setAttribute("transform", "translate(" + n.x + ", " + n.y + ")");
  const outline = document.querySelector("#selection-layer .selection-outline");
  if (outline) {
    outline.setAttribute("x", n.x - 4);
    outline.setAttribute("y", n.y - 4);
  }
  const handle = document.querySelector('#selection-layer .connect-handle[data-node-id="' + n.node_id + '"]');
  if (handle) {
    handle.setAttribute("transform", "translate(" + (n.x + NODE_W + 14) + ", " + (n.y + NODE_H / 2) + ")");
  }
  redrawConnections(nodes, selectedConnection); // 端点移动 → 连线跟随重算
}

// ====== 后端同步 ======
async function loadNodes() {
  try {
    const res = await fetch("/api/nodes");
    const list = await res.json();
    // 位置来自节点自带的 canvas（v1.4）。旧工程 / 坐标被清过的节点由 assignAutoLayout
    // 补网格位（会避开已占用的格子），不再是「每次都按索引重排」。
    nodes = (Array.isArray(list) ? list : []).map(function (n) {
      // normalizeNodeItems 统一负责 executors[]/detections[] 的取值与旧式单对象兜底
      // （它定义在本文件后半段，函数声明提升，运行时可用）
      return normalizeNodeItems(n);
    });
    assignAutoLayout(nodes);
    healLinkedExecutorTypes();
    render();
    setStatus(nodes.length ? ("已加载 " + nodes.length + " 个节点") : "就绪");
  } catch (err) {
    setStatus("加载节点失败：" + err.message);
  }
}

async function createNode(type, x, y) {
  const name = nextNodeName(type);
  try {
    const res = await fetch("/api/nodes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name, type: type, canvas: { x: x, y: y } })
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const saved = await res.json();
    const node = normalizeNodeItems(saved);
    node.name = node.name || name;
    node.type = node.type || type;
    node.x = x;
    node.y = y;
    nodes.push(node);
    selectedNodeId = node.node_id;
    render();
    setStatus("已创建节点 #" + node.node_id + "（" + node.name + "）");
  } catch (err) {
    setStatus("创建节点失败：" + err.message);
  }
}

// ====== 复制节点（v1.5）======
//
// 场景：流程里常有「内容一样、只差一个位置」的块（同一个报警、同一组检测动作）。
// 以前只能拖一个新空块再从头填一遍 —— 用户实际就是这么手抄出 #11 的（名字里还留着「步骤9」）。
//
// 复制规则：**出线不带、关联一律清**。
//   带过来：name（加「副本」后缀）/ type / function / executors / detections / notes，
//           以及 flow 里的 timeout_ms / duration_ms / on_fail_action / max_retry_count / alarm_tag。
//   不带：node_id（后端自动分配）、related_action_id（指向原块会形成自环）、
//         on_success_next_step / on_fail_next_step / outcomes（出线让用户自己连 ——
//         否则复制出来的两个块会指向同一个目标，流程走向变得难以排查）、canvas（换新位置）。
function copyNameOf(base) {
  // "X" → "X（副本）" → "X（副本2）" → …（连点多次不会堆成一串「副本副本」）
  const m = /^(.*?)（副本(\d*)）$/.exec(base || "");
  const stem = m ? m[1] : (base || "");
  const num = m ? (parseInt(m[2], 10) || 1) + 1 : 1;
  return stem + "（副本" + (num > 1 ? num : "") + "）";
}

// 复制出来的块摆在原块右边一格；被占了就往下、往右下找，最后兜底走网格
function freeSlotNear(x, y) {
  const occupied = Object.create(null);
  nodes.forEach(function (n) {
    if (typeof n.x === "number" && typeof n.y === "number") occupied[n.x + "," + n.y] = true;
  });
  const tries = [
    [x + GRID_GAP_X, y],
    [x, y + GRID_GAP_Y],
    [x + GRID_GAP_X, y + GRID_GAP_Y],
    [x - GRID_GAP_X, y + GRID_GAP_Y]
  ];
  for (let i = 0; i < tries.length; i++) {
    if (!occupied[tries[i][0] + "," + tries[i][1]]) return { x: tries[i][0], y: tries[i][1] };
  }
  let slot = 0;
  let pos = gridPos(slot);
  while (occupied[pos.x + "," + pos.y]) pos = gridPos(++slot);
  return pos;
}

// 「复制此块」按钮 / Ctrl+D 共用
async function copySelectedNode() {
  const n = findNode(selectedNodeId);
  if (!n) { setStatus("请先选中一个节点"); return; }

  // 卡片里可能还有没失焦的输入，先收进模型，否则复制出来的是旧值。
  // 只在卡片确实属于当前节点时收 —— 否则会把上一个节点的卡片内容写进这个节点。
  if (cardPanelNodeId === n.node_id) {
    syncItemsFromCards("exec", false);
    syncItemsFromCards("detect", false);
  }

  const flow = ensureFlow(n);
  const pos = freeSlotNear(
    typeof n.x === "number" ? n.x : GRID_ORIGIN_X,
    typeof n.y === "number" ? n.y : GRID_ORIGIN_Y
  );

  const payload = {
    name: copyNameOf(n.name),
    type: n.type || "step",
    notes: n.notes || "",
    function: n.function || "other",
    executors: clonePlain(Array.isArray(n.executors) ? n.executors : []),
    detections: clonePlain(Array.isArray(n.detections) ? n.detections : []),
    flow: {
      timeout_ms: flow.timeout_ms,
      duration_ms: flow.duration_ms,
      on_fail_action: flow.on_fail_action,
      max_retry_count: flow.max_retry_count,
      alarm_tag: flow.alarm_tag
    },
    canvas: { x: pos.x, y: pos.y }
  };

  try {
    const res = await fetch("/api/nodes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const saved = await res.json();
    const node = normalizeNodeItems(saved);
    node.name = node.name || payload.name;
    node.type = node.type || payload.type;
    node.x = pos.x;
    node.y = pos.y;
    node.outcomes = [];          // 出线一律不复制（双保险：后端默认也是空）
    nodes.push(node);
    selectedNodeId = node.node_id;
    cardPanelNodeId = null;      // 选中变了 → 卡片列表下一轮重建，别让旧卡片跟新节点错配
    render();
    setStatus("已复制为 #" + node.node_id + "（" + node.name + "）—— 出线与关联未带过来");
  } catch (err) {
    setStatus("复制节点失败：" + err.message);
  }
}

let syncTimers = {};

// 拖动结束后 500ms 防抖同步（含画布坐标 —— 拖动是唯一改 x / y 的操作）
// phase3-update2-003：executors[]/detections[] 是权威字段，必须一起带上。
// 注意**不能**再回传旧式的 executor/detection 单对象 —— 后端把「只给单对象」理解为
// 「用这一个替换整个列表」，那样会把多动作数组冲成 1 个或 0 个。
// 兼容镜像由后端按数组自动维护，前端不写。
function debouncedSync(nodeId) {
  clearTimeout(syncTimers[nodeId]);
  syncTimers[nodeId] = setTimeout(async function () {
    const n = findNode(nodeId);
    if (!n) return;
    try {
      const res = await fetch("/api/nodes/" + nodeId, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: n.name,
          type: n.type,
          notes: n.notes || "",
          function: n.function || "other",
          executors: Array.isArray(n.executors) ? n.executors : [],
          detections: Array.isArray(n.detections) ? n.detections : [],
          canvas: canvasPayload(n)
        })
      });
      if (res.ok) { setStatus("节点 #" + nodeId + " 已同步到服务器"); scheduleFileWriteback(); }
    } catch (err) {
      /* 静默失败，不打断拖拽体验 */
    }
  }, 500);
}

// 一次 PUT 带上该节点的**全部**可写字段（含 flow / outcomes）。
//
// 为什么必须合并成一个请求：/api/nodes 的写入是「读整份 nodes.json → 改一条 → 整份覆盖」。
// 同一节点同时发两个 PUT，不但会互相覆盖（后到的把先到的字段冲回去），
// 极端情况下两个写操作交错还会把 JSON 文件写坏（尾部残留上一份的长文档片段）。
// 所以凡是「一次操作同时改到 function/executors 和 flow」的地方，都走这里，
// 不要去分别调 debouncedSync + debouncedFlowSync。
function syncNodeAll(nodeId) {
  clearTimeout(syncTimers[nodeId]);
  clearTimeout(syncTimers[nodeId + "_flow"]);
  syncTimers[nodeId] = setTimeout(async function () {
    const n = findNode(nodeId);
    if (!n) return;
    try {
      const res = await fetch("/api/nodes/" + nodeId, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: n.name,
          type: n.type,
          notes: n.notes || "",
          function: n.function || "other",
          executors: Array.isArray(n.executors) ? n.executors : [],
          detections: Array.isArray(n.detections) ? n.detections : [],
          flow: n.flow || {},
          outcomes: n.outcomes || [],
          canvas: canvasPayload(n)
        })
      });
      if (res.ok) { setStatus("节点 #" + nodeId + " 已同步到服务器"); scheduleFileWriteback(); }
    } catch (err) {
      /* 静默失败，不打断编辑体验 */
    }
  }, 500);
}

// ====== 选中 / 属性面板 ======
function selectNode(id) {
  selectedNodeId = id;
  if (id !== connectionSourceId) clearConnectionSelection(false);
  render();
}

function propertyStepHeading(node) {
  if (!node || node.node_id === undefined || node.node_id === null || node.node_id === "") return "";
  return "#" + node.node_id;
}

function syncPropertyStepHeading(node) {
  const badge = document.getElementById("prop-step-no");
  if (!badge) return;
  const text = propertyStepHeading(node);
  badge.textContent = text;
  if (text) badge.removeAttribute("hidden");
  else badge.setAttribute("hidden", "");
}

function refreshProperties() {
  const box = document.getElementById("node-properties");
  const empty = document.querySelector(".properties-panel .no-selection");
  const n = findNode(selectedNodeId);

  if (!n) {
    syncPropertyStepHeading(null);
    if (box) box.style.display = "none";
    if (empty) empty.style.display = "";
    refreshFlowSection();      // 无选中 → 隐藏「流程控制」
    refreshSignalSections();   // 无选中 → 隐藏「信号角色 / 执行机构 / 检测元件」
    return;
  }
  syncPropertyStepHeading(n);
  if (box) box.style.display = "block";
  if (empty) empty.style.display = "none";

  const nameEl = document.getElementById("prop-name");
  const typeEl = document.getElementById("prop-type");
  const notesEl = document.getElementById("prop-notes");
  if (nameEl) nameEl.value = n.name || "";
  if (typeEl) typeEl.value = n.type || "step";
  if (notesEl) notesEl.value = n.notes || "";
  refreshFlowSection();
  refreshSignalSections();
}

// phase3-update2-018：原「保存」按钮（saveNode）已删除 —— 节点上每个可编辑字段
// （名称 / 类型 / 备注 / function / 执行机构 / 检测元件 / flow / 报警内容 / 画布坐标）
// 都是「改了就自动落库」，不再需要手动保存入口。

// 删除按钮 / Delete 键共用
async function deleteSelectedNode() {
  const n = findNode(selectedNodeId);
  if (!n) return;
  const id = n.node_id;
  try {
    const res = await fetch("/api/nodes/" + id, { method: "DELETE" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    nodes = nodes.filter(function (x) { return x.node_id !== id; });
    selectedNodeId = null;
    if (connectionSourceId === id) exitConnectionMode(null);
    // 级联清理：把指向已删节点的出线一并摘掉并回写后端
    await cascadeCleanup(id);
    render();
    setStatus("已删除节点 #" + id);
  } catch (err) {
    setStatus("删除失败：" + err.message);
  }
}

// 删除节点后，清理其他节点里指向它的 outcomes / flow 引用
async function cascadeCleanup(removedId) {
  const affected = nodes.filter(function (n) {
    const hitOutcome = (n.outcomes || []).some(function (o) { return o && o.target_node === removedId; });
    const f = n.flow || {};
    const hitFlow = f.on_success_next_step === removedId
      || f.on_fail_next_step === removedId
      || f.related_action_id === removedId;   // T014
    return hitOutcome || hitFlow;
  });

  for (let i = 0; i < affected.length; i++) {
    const n = affected[i];
    n.outcomes = (n.outcomes || []).filter(function (o) { return !o || o.target_node !== removedId; });
    if (n.flow && typeof n.flow === "object") {
      if (n.flow.on_success_next_step === removedId) n.flow.on_success_next_step = null;
      if (n.flow.on_fail_next_step === removedId) n.flow.on_fail_next_step = null;
      // T014：被关联的对端节点已删 → 关联失效，置回 null（悬空 ID 比没有更糟：Agent 会拿它去查不存在的节点）
      if (n.flow.related_action_id === removedId) n.flow.related_action_id = null;
    }
    try {
      await fetch("/api/nodes/" + n.node_id, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ outcomes: n.outcomes, flow: n.flow || {} })
      });
    } catch (err) {
      /* 尽力而为，不阻断删除流程 */
    }
  }
  return affected.length;
}

// ====== 连线 UI（phase3-004）======

// 在选中节点右侧画一个 "+" 手柄
// phase3-update2-006：按住手柄即开始拖拽拉线（不再靠点击进入两步连线）
function showConnectButton(nodeId) {
  const selLayer = document.getElementById("selection-layer");
  if (!selLayer) return;
  if (nodeId === null || nodeId === undefined) return;
  const n = findNode(nodeId);
  if (!n) return;

  const g = svgEl("g", {
    class: "connect-handle",
    "data-node-id": nodeId,
    transform: "translate(" + (n.x + NODE_W + 14) + ", " + (n.y + NODE_H / 2) + ")"
  });
  g.appendChild(svgEl("circle", { class: "connect-handle-bg", cx: 0, cy: 0, r: 10 }));
  const t = svgEl("text", { class: "connect-handle-text", x: 0, y: 0, "text-anchor": "middle" });
  t.textContent = "+";
  g.appendChild(t);
  selLayer.appendChild(g);
}

// ====== phase3-update2-006：拖拽拉线 ======

// 拖拽预览线的起点（源节点右侧中心，与最终连线一致）
function dragStartPoint(node) {
  return { x: node.x + NODE_W, y: node.y + NODE_H / 2 };
}

// 拖拽预览线的终点：悬停到目标节点上时吸附到其入线点，否则就是鼠标当前位置
function dragEndPoint(state) {
  const tgt = state.hoverTargetId !== null ? findNode(state.hoverTargetId) : null;
  if (tgt) return connectionEnd(tgt);
  return { x: state.curX, y: state.curY };
}

// 画/更新拖拽中的预览线（虚线，跟随鼠标）
function drawDragLine() {
  const layer = document.getElementById("drag-layer");
  if (!layer || !dragConn) return;
  const src = findNode(dragConn.sourceId);
  if (!src) return;

  clearDragLine();
  const s = dragStartPoint(src);
  const e = dragEndPoint(dragConn);
  const dx = Math.max(40, Math.abs(e.x - s.x) * 0.5);
  const d = "M " + s.x + " " + s.y +
            " C " + (s.x + dx) + " " + s.y +
            ", " + (e.x - dx) + " " + e.y +
            ", " + e.x + " " + e.y;

  const g = svgEl("g", { class: "drag-conn" });
  // 加宽透明命中区不需要（不可点），只画一条可见虚线
  g.appendChild(svgEl("path", { class: "drag-conn-path", d: d, fill: "none" }));
  layer.appendChild(g);
}

// 清除预览线的图形（只清 DOM，不动 drop-ok / 手柄 dragging 等状态类，
// 否则 drawDragLine 内部的清理会把刚设好的状态类一起擦掉）
function clearDragLine() {
  const layer = document.getElementById("drag-layer");
  if (!layer) return;
  while (layer.firstChild) layer.removeChild(layer.firstChild);
}

// 高亮可放置的目标节点
function setDropHover(nodeId) {
  if (dragConn && dragConn.hoverTargetId === nodeId) return;
  clearDropHover();
  if (!dragConn) return;
  dragConn.hoverTargetId = nodeId;
  const layer = document.getElementById("drag-layer");
  if (layer) layer.classList.toggle("drop-ok", nodeId !== null);
  if (nodeId === null || nodeId === undefined) return;
  const g = document.querySelector('#nodes-layer .node[data-node-id="' + nodeId + '"]');
  if (g) g.classList.add("drop-hover");
}

function clearDropHover() {
  const list = document.querySelectorAll("#nodes-layer .node.drop-hover");
  for (let i = 0; i < list.length; i++) list[i].classList.remove("drop-hover");
  if (dragConn) dragConn.hoverTargetId = null;
}

// 在手柄上按下 → 进入拖拽拉线
function beginDragConnection(sourceId, evt) {
  const src = findNode(sourceId);
  if (!src) { setStatus("请先选中一个节点"); return; }

  // T015：先把上一次可能还挂着的连线态清干净（类型弹窗 / connectionMode / 拖拽残留）。
  // 否则「选中 A → 拉线到 B → 弹出类型选择」之后，再按住 + 手柄重新拉线时，
  // 旧弹窗与旧 pendingTargetId 会残留到新流程里，表现为「弹窗指着上一个目标」的错乱。
  exitConnectionMode(null);

  const p = svgPoint(evt);
  dragConn = { sourceId: sourceId, curX: p.x, curY: p.y, hoverTargetId: null,
               lastClientX: evt.clientX, lastClientY: evt.clientY };
  startEdgePan();     // T026：拖到画布边缘时画面自己走，跨度再大也连得上

  const svg = document.getElementById("main-svg");
  if (svg) svg.classList.add("connecting");

  // 手柄按下的视觉反馈
  const h = document.querySelector('#selection-layer .connect-handle[data-node-id="' + sourceId + '"]');
  if (h) h.classList.add("dragging");

  // 命中测试：光标下如果是节点（且不是自己），就高亮它
  updateDragHover(evt);
  drawDragLine();
  setStatus(src.type === "branch"
    ? "拖到目标块上松手：这条线和分支上已有的线同时开始（Esc 取消）"
    : "拖到目标块上松手连线（Esc 取消）");
}

// 拖拽过程中更新悬停目标（用坐标反查，不依赖事件冒泡，稳）
function updateDragHover(evt) {
  if (!dragConn) return;
  const svg = document.getElementById("main-svg");
  if (!svg) return;
  const pt = svgPoint(evt);
  dragConn.curX = pt.x;
  dragConn.curY = pt.y;
  // T026：记下屏幕坐标 —— 边缘自动平移时指针是不动的，只能靠这份坐标算"贴哪边了"
  dragConn.lastClientX = evt.clientX;
  dragConn.lastClientY = evt.clientY;

  const el = document.elementFromPoint(evt.clientX, evt.clientY);
  const nodeEl = el && el.closest ? el.closest(".node") : null;
  if (!nodeEl) { setDropHover(null); drawDragLine(); return; }
  const id = Number(nodeEl.getAttribute("data-node-id"));
  if (id === dragConn.sourceId) { setDropHover(null); drawDragLine(); return; } // 不能连自己
  setDropHover(id);
  drawDragLine();
}

// 松手：落在节点上 → 弹类型选择；否则取消
function finishDragConnection(evt) {
  if (!dragConn) return;
  const sourceId = dragConn.sourceId;
  const targetId = dragConn.hoverTargetId;

  // 先算命中，再清理（清理会清空 dragConn）
  let hitId = null;
  const el = evt ? document.elementFromPoint(evt.clientX, evt.clientY) : null;
  const nodeEl = el && el.closest ? el.closest(".node") : null;
  if (nodeEl) {
    const id = Number(nodeEl.getAttribute("data-node-id"));
    if (id !== sourceId) hitId = id;
  }

  endDragConnection();
  if (hitId === null) {
    // T015：松手落在空处 → 整条连线操作作废。
    // 这里必须走 exitConnectionMode，否则连接态与类型弹窗会留成「关不掉」的状态。
    exitConnectionMode("已取消连线（松手处不是目标节点）");
    return;
  }

  const srcNode = findNode(sourceId);
  if (srcNode && srcNode.type === "branch") {
    addParallelTarget(sourceId, hitId);
    return;
  }

  connectionMode = true;
  connectionSourceId = sourceId;
  pendingTargetId = hitId;
  const svg = document.getElementById("main-svg");
  if (svg) svg.classList.add("connecting");
  showTypePopup(evt.clientX, evt.clientY);
  setStatus("请选择连线类型：#" + sourceId + " → #" + hitId);
}

// 结束拖拽并清理所有临时状态（不动 connectionMode 那套）
function endDragConnection() {
  clearDragLine();
  clearDropHover();
  const layer = document.getElementById("drag-layer");
  if (layer) layer.classList.remove("drop-ok");
  const h = document.querySelector("#selection-layer .connect-handle.dragging");
  if (h) h.classList.remove("dragging");
  dragConn = null;
}

// ===== T026：拖线到画布边缘，画面自动跟着走 =====
// 为什么必须有这一段：
//   updateCanvasSize() 里画布宽度恒等于容器宽（原注释「宽度方向暂不撑开」），
//   所以横向**没有滚动条**，远处的块只能靠平移才看得见；而拖线时左键已经被占住，
//   腾不出手再去拖空白平移 —— 结果就是「跨度超过一屏的两个块永远连不上」。
// 做法：拖线期间开一个 rAF 循环，指针贴近画布某条边就按"贴多近"持续推 pan，
//   越贴边越快；松手（dragConn 被清空）那一帧自动退出，不会留个空转的循环。
let edgePanRAF = null;
let edgePanLastTs = 0;
// T027：实际速度与"目标速度"分开存 —— 每帧向目标逼近，而不是直接用目标速度。
// 这是"顺滑"的关键：指针一进触发区，速度从 0 平滑加到这个位置该有的值；
// 指针离开边缘，速度再平滑回 0（短距离滑行），不会一停一顿。
let edgePanVX = 0;
let edgePanVY = 0;

// 贴边深度 → 目标速度：0 最深（全速），EDGE_PAN_ZONE 最浅（起步速度）。
// 用 1.6 次幂：刚进区就有 180px/s（感觉得到在动），越贴边涨得越快，贴死约 1400px/s。
function edgePanSpeed(pen) {
  const t = Math.max(0, Math.min(1, pen / EDGE_PAN_ZONE));
  const near = 1 - t;    // 1 = 贴死，0 = 刚好进区
  return EDGE_PAN_MIN_PX_SEC +
         (EDGE_PAN_MAX_PX_SEC - EDGE_PAN_MIN_PX_SEC) * Math.pow(near, 1.6);
}

function startEdgePan() {
  if (edgePanRAF !== null) return;   // 已经在跑，别叠出两个循环（会变成双倍速）
  edgePanLastTs = 0;
  edgePanVX = 0;
  edgePanVY = 0;
  edgePanRAF = requestAnimationFrame(edgePanTick);
}

function edgePanTick(ts) {
  if (!dragConn) { edgePanRAF = null; edgePanVX = 0; edgePanVY = 0; return; }   // 松手 / 取消 → 收工

  const cont = document.querySelector(".canvas-container");
  const px = dragConn.lastClientX;
  const py = dragConn.lastClientY;
  if (!cont || px === undefined) { edgePanRAF = requestAnimationFrame(edgePanTick); return; }

  // 中键正按着拖画面时，这段让路 —— 否则两只手同时在推 pan，速度会叠成两倍
  if (middlePan) { edgePanRAF = requestAnimationFrame(edgePanTick); return; }

  const r = cont.getBoundingClientRect();
  const now = typeof ts === "number" ? ts : performance.now();
  const dt = edgePanLastTs ? Math.min(64, now - edgePanLastTs) : 16;  // 卡顿时最多按 64ms 算，防一跳老远
  edgePanLastTs = now;

  let tx = 0, ty = 0;
  // 只在画布内部推：指针飘到侧栏/属性面板上时不该继续自己跑
  if (px >= r.left && px <= r.right && py >= r.top && py <= r.bottom) {
    const dl = px - r.left, dr = r.right - px;
    const dtp = py - r.top, db = r.bottom - py;
    // pan 是"内容在屏幕上的偏移"：想往左看 → 内容右移 → panX 增大，反之减小
    if (dl < EDGE_PAN_ZONE) tx += edgePanSpeed(dl);
    if (dr < EDGE_PAN_ZONE) tx -= edgePanSpeed(dr);
    if (dtp < EDGE_PAN_ZONE) ty += edgePanSpeed(dtp);
    if (db < EDGE_PAN_ZONE) ty -= edgePanSpeed(db);
  }

  // 指数逼近：每帧把差距吃掉一部分。
  // 加速用 90ms（起步绵），离开边缘回零用 22ms（收尾干脆，只滑几像素，不误落点）。
  const easing = (tx || ty) ? EDGE_PAN_EASE_MS : EDGE_PAN_STOP_MS;
  const k = 1 - Math.exp(-dt / easing);

  edgePanVX += (tx - edgePanVX) * k;
  edgePanVY += (ty - edgePanVY) * k;
  // 已经小到看不出来就归零，免得留个永远转的亚像素循环
  if (Math.abs(edgePanVX) < 0.5 && !tx) edgePanVX = 0;
  if (Math.abs(edgePanVY) < 0.5 && !ty) edgePanVY = 0;

  if (edgePanVX || edgePanVY) {
    panX += edgePanVX * dt / 1000;
    panY += edgePanVY * dt / 1000;
    updateCanvasSize();     // 内部会 applyZoom()，画布尺寸也随之重算
    // 指针没动、画面动了 → 光标底下的块可能已经换人，悬停高亮和预览线要跟着重算
    updateDragHover({ clientX: px, clientY: py });
  }

  edgePanRAF = requestAnimationFrame(edgePanTick);
}

// 进入连线模式（属性面板按钮 startConnect 与节点 "+" 手柄都走这里）
function enterConnectionMode(sourceId) {
  const src = findNode(sourceId);
  if (!src) { setStatus("请先选中一个节点"); return; }
  connectionMode = true;
  connectionSourceId = sourceId;
  pendingTargetId = null;
  const svg = document.getElementById("main-svg");
  if (svg) svg.classList.add("connecting");
  setStatus("连线模式：请点击目标节点（点空白处取消）");
}

function exitConnectionMode(msg) {
  connectionMode = false;
  connectionSourceId = null;
  pendingTargetId = null;
  const svg = document.getElementById("main-svg");
  if (svg) svg.classList.remove("connecting");
  // phase3-update2-006：退出时一并清掉拖拽残留，避免线/高亮变成关不掉的黑狗皮膏药
  endDragConnection();
  hideTypePopup();
  if (msg) setStatus(msg);
}

// 属性面板「+ 连接节点」按钮入口（index.html 内联 onclick 调用）
function startConnect() {
  if (selectedNodeId === null || selectedNodeId === undefined) {
    setStatus("请先选中一个节点");
    return;
  }
  enterConnectionMode(selectedNodeId);
}

// phase3-update2-006：弹窗默认显示在鼠标「上方」，不再压住指针；
// 靠近视口上/右边缘时自动翻转，保证完整可见
function showTypePopup(clientX, clientY) {
  const el = document.getElementById("conn-type-popup");
  if (!el) return;
  el.style.display = "block";
  // 先量一次尺寸（此时已 block，能拿到真实宽高）
  const w = el.offsetWidth || 132;
  const h = el.offsetHeight || 101;
  const GAP = 14;

  let left = clientX - w / 2;          // 水平居中于鼠标
  let top = clientY - h - GAP;         // 默认放在鼠标上方

  if (top < 8) top = clientY + GAP;    // 上方放不下 → 翻到下方
  if (left < 8) left = 8;
  if (left + w > window.innerWidth - 8) left = Math.max(8, window.innerWidth - w - 8);

  el.style.left = Math.round(left) + "px";
  el.style.top = Math.round(top) + "px";
}

function hideTypePopup() {
  const el = document.getElementById("conn-type-popup");
  if (el) el.style.display = "none";
}

// 弹出框中选了「成功路径 / 失败路径」
function chooseConnectionType(actionType) {
  const fromId = connectionSourceId;
  const toId = pendingTargetId;
  hideTypePopup();
  exitConnectionMode(null);
  if (fromId === null || fromId === undefined || toId === null || toId === undefined) return;
  commitDrawnConnection(fromId, toId, actionType);
}

// 普通步骤的那一条成功出线。没有则返回 null。
function successTargetOf(n) {
  if (!n) return null;
  const list = n.outcomes || [];
  for (let i = 0; i < list.length; i++) {
    const o = list[i];
    if (!o || o.target_node === null || o.target_node === undefined) continue;
    if (o.action_type === "on_success" || !o.action_type) return o.target_node;
  }
  const f = n.flow || {};
  if (f.on_success_next_step === null || f.on_success_next_step === undefined) return null;
  return f.on_success_next_step;
}

// 分支上的出线全部改成「同时开始」，单一下一步清空。目标不丢。
function normalizeBranchOutcomes(n) {
  if (!n || n.type !== "branch") return;
  const flow = ensureFlow(n);
  const targets = [];
  const cleaned = [];
  function add(id, condition) {
    if (id === null || id === undefined || id === "") return;
    const num = Number(id);
    if (!isFinite(num)) return;
    if (targets.indexOf(num) >= 0) return;
    targets.push(num);
    cleaned.push({
      condition: typeof condition === "string" ? condition : "",
      target_node: num,
      action_type: "parallel"
    });
  }
  (n.outcomes || []).forEach(function (o) {
    if (o) add(o.target_node, o.condition);
  });
  add(flow.on_success_next_step, "");
  add(flow.on_fail_next_step, "");
  n.outcomes = cleaned;
  flow.on_success_next_step = null;
  flow.on_fail_next_step = null;
}

// 用户拉完一条线之后怎么落：
// 分支 → 再加一条同时开始的线
// 判断 → 仍是成功 / 失败各一条（后画的盖住同类型的旧线）
// 普通步骤、汇合、结束 → 成功线最多一条；再画第二条成功线就在中间插入分支
async function commitDrawnConnection(fromId, toId, actionType) {
  const src = findNode(fromId);
  if (!src || !findNode(toId) || fromId === toId) {
    setStatus("连线失败");
    return false;
  }
  if (src.type === "branch") return addParallelTarget(fromId, toId);
  if (src.type === "decision" || actionType === "on_fail") {
    return createConnection(fromId, toId, actionType);
  }
  const existing = successTargetOf(src);
  if (existing === null || existing === undefined) {
    return createConnection(fromId, toId, "on_success");
  }
  if (Number(existing) === Number(toId)) {
    setStatus("这条成功线已经连到 #" + toId);
    return false;
  }
  return insertBranchBetween(fromId, existing, toId);
}

async function putNodeFlow(nodeId, outcomes, flow) {
  const res = await fetch("/api/nodes/" + nodeId, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ outcomes: outcomes, flow: flow })
  });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return res.json();
}

// 从分支再拉一条线：和已有出线同时开始。
async function addParallelTarget(fromId, toId) {
  const src = findNode(fromId);
  const tgt = findNode(toId);
  if (!src || !tgt || fromId === toId) { setStatus("连线失败"); return false; }
  normalizeBranchOutcomes(src);
  const exists = (src.outcomes || []).some(function (o) {
    return o && Number(o.target_node) === Number(toId);
  });
  if (exists) {
    setStatus("分支已经连到 #" + toId);
    return false;
  }
  src.outcomes.push({ condition: "", target_node: toId, action_type: "parallel" });
  const flow = ensureFlow(src);
  flow.on_success_next_step = null;
  flow.on_fail_next_step = null;
  try {
    const saved = await putNodeFlow(fromId, src.outcomes, src.flow);
    src.outcomes = Array.isArray(saved.outcomes) ? saved.outcomes : src.outcomes;
    src.flow = (saved.flow && typeof saved.flow === "object") ? saved.flow : src.flow;
    render();
    setStatus("分支 #" + fromId + " 增加一条同时开始的线 → #" + toId + " " + (tgt.name || ""));
    return true;
  } catch (err) {
    setStatus("连线保存失败：" + err.message);
    return false;
  }
}

// 普通步骤已有一条成功线，用户又拉了一条：在中间插入分支，两条目标同时开始。
async function insertBranchBetween(fromId, oldTarget, newTarget) {
  const src = findNode(fromId);
  if (!src) return false;
  const pos = freeSlotNear(
    typeof src.x === "number" ? src.x : GRID_ORIGIN_X,
    typeof src.y === "number" ? src.y : GRID_ORIGIN_Y
  );
  let oldCondition = "";
  (src.outcomes || []).forEach(function (o) {
    if (o && o.action_type === "on_success" && Number(o.target_node) === Number(oldTarget)) {
      oldCondition = o.condition || "";
    }
  });

  let branch;
  try {
    const res = await fetch("/api/nodes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        name: nextNodeName("branch"),
        type: "branch",
        canvas: { x: pos.x, y: pos.y },
        outcomes: [
          { condition: oldCondition, target_node: oldTarget, action_type: "parallel" },
          { condition: "", target_node: newTarget, action_type: "parallel" }
        ],
        flow: { on_success_next_step: null, on_fail_next_step: null, join_mode: null }
      })
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    branch = normalizeNodeItems(await res.json());
    branch.x = pos.x;
    branch.y = pos.y;
  } catch (err) {
    setStatus("插入分支失败：" + err.message);
    return false;
  }

  const flow = ensureFlow(src);
  src.outcomes = (src.outcomes || []).filter(function (o) {
    return o && o.action_type !== "on_success";
  });
  src.outcomes.push({ condition: "", target_node: branch.node_id, action_type: "on_success" });
  flow.on_success_next_step = branch.node_id;

  try {
    const saved = await putNodeFlow(fromId, src.outcomes, src.flow);
    src.outcomes = Array.isArray(saved.outcomes) ? saved.outcomes : src.outcomes;
    src.flow = (saved.flow && typeof saved.flow === "object") ? saved.flow : src.flow;
  } catch (err) {
    nodes.push(branch);
    render();
    setStatus("分支已建好，但上一步没改成功：" + err.message);
    return false;
  }

  nodes.push(branch);
  render();
  const oldNode = findNode(oldTarget);
  const newNode = findNode(newTarget);
  setStatus("已插入分支 #" + branch.node_id + "：#" + fromId + " 做完后，#" +
    oldTarget + " " + ((oldNode && oldNode.name) || "") + " 和 #" +
    newTarget + " " + ((newNode && newNode.name) || "") + " 同时开始");
  showToast("已自动加上分支，两条路同时开始", "ok");
  return true;
}

// 创建连线：写本节点 outcomes + flow，再 PUT 落库
async function createConnection(fromId, toId, actionType) {
  if (fromId === toId) { setStatus("不能连接到自身"); return false; }
  const src = findNode(fromId);
  const tgt = findNode(toId);
  if (!src || !tgt) { setStatus("连线失败：节点不存在"); return false; }

  if (!Array.isArray(src.outcomes)) src.outcomes = [];
  const entry = src.outcomes.filter(function (o) { return o && o.action_type === actionType; })[0];
  // phase3-update2-006：同一动作类型已存在连线时按「覆盖」处理，并如实告知
  let overwrote = false;
  if (entry) {
    overwrote = true;
    entry.target_node = toId;
  } else {
    src.outcomes.push({ condition: "", target_node: toId, action_type: actionType });
  }

  if (!src.flow || typeof src.flow !== "object") src.flow = {};
  if (actionType === "on_success") src.flow.on_success_next_step = toId;
  if (actionType === "on_fail") src.flow.on_fail_next_step = toId;

  try {
    const res = await fetch("/api/nodes/" + fromId, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outcomes: src.outcomes, flow: src.flow })
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const saved = await res.json();
    src.outcomes = Array.isArray(saved.outcomes) ? saved.outcomes : src.outcomes;
    src.flow = (saved.flow && typeof saved.flow === "object") ? saved.flow : src.flow;
    scheduleFileWriteback();
    render();
    setStatus((overwrote ? "已覆盖原有" : "已建立") + (ACTION_NAMES[actionType] || actionType) + "路径：#" + fromId + " → #" + toId);
    return true;
  } catch (err) {
    setStatus("连线保存失败：" + err.message);
    return false;
  }
}

// 移除某条出线（属性面板「出线管理」里的删除按钮 / 选中连线后按 Delete）
async function removeConnection(nodeId, actionType, targetId) {
  const n = findNode(nodeId);
  if (!n) return false;
  if (n.type === "branch" || actionType === "parallel") {
    n.outcomes = (n.outcomes || []).filter(function (o) {
      return !o || Number(o.target_node) !== Number(targetId);
    });
    if (n.flow && typeof n.flow === "object") {
      n.flow.on_success_next_step = null;
      n.flow.on_fail_next_step = null;
    }
  } else {
    n.outcomes = (n.outcomes || []).filter(function (o) { return !o || o.action_type !== actionType; });
    if (n.flow && typeof n.flow === "object") {
      if (actionType === "on_success") n.flow.on_success_next_step = null;
      if (actionType === "on_fail") n.flow.on_fail_next_step = null;
    }
  }
  clearConnectionSelection(false);
  try {
    const res = await fetch("/api/nodes/" + nodeId, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outcomes: n.outcomes, flow: n.flow || {} })
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const saved = await res.json();
    n.outcomes = Array.isArray(saved.outcomes) ? saved.outcomes : n.outcomes;
    n.flow = (saved.flow && typeof saved.flow === "object") ? saved.flow : n.flow;
    render();
    setStatus("已删除连线：#" + nodeId + " 的" + (ACTION_NAMES[actionType] || actionType) + "路径");
    return true;
  } catch (err) {
    setStatus("删除连线失败：" + err.message);
    return false;
  }
}

function selectConnection(sourceId, actionType, targetId) {
  selectedConnection = { sourceId: sourceId, actionType: actionType, targetId: targetId };
  render();
  setStatus("已选中连线：#" + sourceId + " 的" + (ACTION_NAMES[actionType] || actionType) + "路径（按 Delete 删除）");
}

function clearConnectionSelection(doRender) {
  if (!selectedConnection) return;
  selectedConnection = null;
  if (doRender !== false) render();
}

// phase3-update2-018：原「属性面板出线列表」（refreshConnectionsList）已删除。
// 面板里的出线清单与画布上的连线重复，用户要求去掉 —— 现在：
//   连线 → 面板「+ 连接节点」按钮（或画布上按住 '+' 拖拽）
//   看线 → 直接看画布
//   删线 → 点画布上那条线（selectConnection）→ 按 Delete（见 bindKeyboard）
// removeConnection() 本身保留：画布删线与级联清理都还在用它。

// ====== 失败处理面板（phase3-005）======

// 失败动作取值必须与 core/schema.py 的 FAIL_ACTIONS 常量保持一致
const FAIL_ACTIONS = ["alarm_stop", "alarm_pause", "retry", "ignore", "rollback"];
const FAIL_ACTION_NAMES = {
  alarm_stop: "报警停止",
  alarm_pause: "报警暂停",
  retry: "重试",
  ignore: "忽略",
  rollback: "回滚"
};
const FLOW_TIMEOUT_DEFAULT = 5000;

// 面板用秒，文件里用毫秒。空 = 没有固定时长。不从步骤名字里拆时间。
function durationSecondsText(ms) {
  if (typeof ms !== "number" || !isFinite(ms) || ms <= 0) return "";
  return String(Math.round(ms) / 1000);
}

// 空字符串 → null。还没打完的非法数字 → undefined（先别写入）。
function durationMsFromSecondsInput(text) {
  const raw = String(text == null ? "" : text).trim();
  if (raw === "") return null;
  const sec = Number(raw);
  if (!isFinite(sec) || sec <= 0) return undefined;
  return Math.round(sec * 1000);
}

// 取节点的 flow；缺失或不完整时补齐为 schema.Flow 的默认结构
// 注意：这里重建的键集必须覆盖 schema.Flow 的**全部**字段，
// 漏掉哪个键就会在下次刷新面板时把它悄悄丢掉
// phase3-update2-005 T009：已移除 entry_condition / entry_devices（前置条件改由连线拓扑推导）；
// 为兼容旧 JSON，这里仍读取这两个键并原样带回，但不再渲染到界面、也不会新写入。
function ensureFlow(n) {
  if (!n) return null;
  const f = (n.flow && typeof n.flow === "object") ? n.flow : {};
  n.flow = {
    entry_condition: typeof f.entry_condition === "string" ? f.entry_condition : "",
    entry_devices: Array.isArray(f.entry_devices)
      ? f.entry_devices.filter(function (item) { return item && typeof item === "object"; }).map(normalizeEntryDeviceItem)
      : [],
    on_success_next_step: (f.on_success_next_step === undefined) ? null : f.on_success_next_step,
    on_fail_action: FAIL_ACTIONS.indexOf(f.on_fail_action) >= 0 ? f.on_fail_action : "alarm_stop",
    on_fail_next_step: (f.on_fail_next_step === undefined) ? null : f.on_fail_next_step,
    timeout_ms: (typeof f.timeout_ms === "number" && f.timeout_ms > 0) ? f.timeout_ms : FLOW_TIMEOUT_DEFAULT,
    // 本步时长（毫秒）。必须留在重建键集里，否则面板一刷新就把填过的时长丢掉。
    // 空、0、非数字 = 没有固定时长。不根据步骤名字填写。
    duration_ms: (typeof f.duration_ms === "number" && isFinite(f.duration_ms) && f.duration_ms > 0)
      ? Math.round(f.duration_ms) : null,
    // 同一台设备的另一步。必须列在这里 —— 本函数是「重建键集」，漏一个键就会在下次刷新面板时把它丢掉。
    related_action_id: (f.related_action_id === undefined) ? null : f.related_action_id,
    // v1.4：decision 重试上限。同样必须列入，否则面板一刷新就被抹掉。
    // 只接受正整数，其余（null / 空 / 非数字）一律归 null = 不限次。
    max_retry_count: (typeof f.max_retry_count === "number" && isFinite(f.max_retry_count) && f.max_retry_count > 0)
      ? Math.round(f.max_retry_count) : null,
    // v1.5：报警标识（同一个报警由多个节点触发时，这几处填同一个值）。
    // 同样必须列入「重建键集」，否则面板一刷新就把用户填的标识抹掉。
    alarm_tag: typeof f.alarm_tag === "string" ? f.alarm_tag : "",
    // v1.9：动作方向。必须列在重建键集里，否则面板一刷新就丢。
    // 藏起来也不许改成空 —— 只接受 same / reverse / stop / home，别的（含没填）归 null。
    action_direction: (f.action_direction === "same" || f.action_direction === "reverse" || f.action_direction === "stop" || f.action_direction === "home")
      ? f.action_direction : null,
    // 伺服 / 电动推杆「是否同一位置」。只认布尔。藏起来不清成 false。
    same_position: f.same_position === true ? true : (f.same_position === false ? false : null),
    // 汇合固定是「全部到齐再继续」。其它块没有这个意思，写成 null，不要写成 false。
    join_mode: n.type === "merge" ? "and" : null
  };
  return n.flow;
}

function makeOption(text, value) {
  const opt = document.createElement("option");
  opt.value = value;
  opt.textContent = text;
  return opt;
}

// 目标 id → 展示文本；目标已不存在时明确标出（级联清理兜底）
function flowTargetLabel(targetId) {
  if (targetId === null || targetId === undefined) return "";
  const t = findNode(targetId);
  return "#" + targetId + (t ? (" " + (t.name || "")) : " (已失效)");
}

// 选中下拉框的目标值；候选里没有该节点时回落到空选项
function flowSelectValue(selectEl, targetId) {
  if (!selectEl) return;
  const raw = (targetId === null || targetId === undefined) ? "" : String(targetId);
  selectEl.value = raw;
  if (selectEl.value !== raw) selectEl.value = "";
}

// 节点选中/取消选中时，刷新「流程控制」区域的全部字段与候选节点
function refreshFlowSection() {
  const section = document.getElementById("flow-section");
  if (!section) return;

  const n = findNode(selectedNodeId);
  if (!n) {
    section.style.display = "none";
    return;
  }
  section.style.display = "block";

  const flow = ensureFlow(n);
  const rule = sectionRuleFor(n);

  const actionEl = document.getElementById("flow-fail-action");
  const timeoutEl = document.getElementById("flow-timeout-ms");
  const durationEl = document.getElementById("flow-duration-sec");
  const retrySec = document.getElementById("flow-retry-section");
  const retryEl = document.getElementById("flow-max-retry");
  const failSec = document.getElementById("flow-fail-section");
  const timeoutSec = document.getElementById("flow-timeout-section");
  const durationSec = document.getElementById("flow-duration-section");

  // phase3-update2-018：原先这里还要渲染「成功→下一个节点 / 失败→下一个节点」两个下拉
  // （candidates 列表 + 结果标签 + 灰态提示）。去向现在一律由连线决定（面板「+ 连接节点」
  // 或画布 '+' 拖拽），这三个控件连同候选列表与提示文案一起删除。
  // 数据不变：仍写在 flow.on_success_next_step / on_fail_next_step + outcomes[]。

  if (actionEl) actionEl.value = flow.on_fail_action;
  if (timeoutEl) timeoutEl.value = flow.timeout_ms;
  if (durationEl) durationEl.dataset.nodeId = String(n.node_id);
  if (durationEl && document.activeElement !== durationEl) {
    const text = durationSecondsText(flow.duration_ms);
    if (durationEl.value !== text) durationEl.value = text;
  }

  // 只藏 UI、不动数据。汇合/分支/结束收起失败动作和超时；本步时长只给普通步骤；重试只给判断块。
  showEl(failSec, rule.fail);
  showEl(timeoutSec, rule.timeout);
  showEl(durationSec, rule.duration);
  showEl(retrySec, rule.retry);
  refreshDurationWarn(flow);
  if (retryEl) retryEl.value = (flow.max_retry_count === null || flow.max_retry_count === undefined)
    ? "" : String(flow.max_retry_count);

  refreshAlarmSection(n, flow);
  const alarmOn = !!(el("flow-alarm-section") && el("flow-alarm-section").style.display !== "none");
  section.style.display = (rule.fail || rule.timeout || rule.duration || rule.retry || alarmOn) ? "block" : "none";
}

function refreshDurationWarn(flow) {
  const warn = el("flow-duration-warn");
  if (!warn) return;
  const held = flow && flow.duration_ms;
  const limit = flow && flow.timeout_ms;
  const over = typeof held === "number" && held > 0 && typeof limit === "number" && limit > 0 && held > limit;
  warn.textContent = over ? "本步时长比超时还长。到了超时会先报警，这一步还没做完。" : "";
  showEl(warn, over);
}

// v1.5：报警标识区（跨节点的「同一个报警」约定）。
//
// 为什么要有它：一个报警常常在多个节点触发（取袋失败、放袋失败都归同一条）。
// 光靠 node_id 和相似的名字，下游 Agent 无法判断这是同一条还是两条，
// 只能按节点数各做一套。填同一个标识 = 明确告诉 Agent「这几处是同一条」。
//
// ⚠️ 语义边界（用户 2026-10-12 明确）：**它只是「同一条报警」的参考标签，
// 不代表这个节点一定要有 DO 输出点**。报警有时只是给下游 Agent 写程序时的参考信息，
// 是否分配报警位 / 报警输出由实际配置（信号角色 + 器件库）决定，alarm_tag 不作为依据。
//
// 露出规则（2026-10-12 改）：**所有非结构节点常驻一行**，标「可选」；结构节点（汇合/分支/结束）不显示。
// 旧规则是「信号角色 = 报警指示(DO) 或已填过值才显示」—— 实测在真实数据上直接失效：
// #9 / #21 这类报警块的信号角色是 other、标识又是空的，框被藏住 → 用户根本填不进去。
// 又因为「同一个报警」多半是**手填**出来的（不一定靠复制带过来），
// 所以不能按拓扑或角色动态显隐 —— 那会让用户在某些块上找不到这个格子。

// 一条报警的「内容」：优先取已填的报警内容（存在 flow.alarm_tag）；
// 没填、但标了「报警提示（无 DO）」角色的节点，用**节点名**兜底。
//
// 为什么要有兜底：候选池的货源如果只有「手填过的内容」，那第一个报警块不填，
// 后面的块下拉就永远是空的（实测就是这样 —— #9 没填，用户在下拉里选不到任何东西）。
// 加上兜底后，「标上角色」这一步本身 = 把这条报警登记进候选池，
// 后一个同报警的块打开下拉就有东西可选。
function alarmContentOf(x) {
  if (!x) return "";
  const t = (x.flow && typeof x.flow.alarm_tag === "string") ? x.flow.alarm_tag.trim() : "";
  if (t) return t;
  if ((x.function || "other") === "alarm_notice") return (x.name || "").trim();
  return "";
}

// 工程里出现过的报警内容 → { 内容: [node_id, ...] }（用于下拉候选 + 互指提示）
function alarmTagUsage() {
  const map = Object.create(null);
  nodes.forEach(function (x) {
    const t = alarmContentOf(x);
    if (!t) return;
    (map[t] || (map[t] = [])).push(x.node_id);
  });
  return map;
}

function refreshAlarmSection(n, flow) {
  const sec = el("flow-alarm-section");
  if (!sec) return;
  const rule = n ? sectionRuleFor(n) : null;
  showEl(sec, !!(rule && rule.alarm));

  const f = flow && typeof flow === "object" ? flow : (n ? ensureFlow(n) : null);
  const tag = (f && typeof f.alarm_tag === "string") ? f.alarm_tag : "";
  const inp = el("flow-alarm-tag");
  // 值没变就不碰 DOM —— 否则用户正在输入时会被重设 value 打断光标位置
  if (inp && inp.value !== tag) inp.value = tag;

  // 下拉候选 = 工程里已经用过的标识（避免手打错字，把一条报警拆成两条）
  const dl = el("flow-alarm-options");
  if (dl) {
    const usage = alarmTagUsage();
    dl.innerHTML = "";
    Object.keys(usage).sort().forEach(function (t) {
      const o = document.createElement("option");
      o.value = t;
      o.label = "#" + usage[t].join(" / #");
      dl.appendChild(o);
    });
  }
  refreshAlarmEcho(n, tag);
}

// 互指提示：这个标识还被哪些块用着 —— 让用户一眼确认「两处真的对上了」
function refreshAlarmEcho(n, tag) {
  const echo = el("flow-alarm-echo");
  if (!echo) return;
  // 用「有效报警内容」比对：标了角色但没手填的块，拿节点名参与比较
  const cur = n ? alarmContentOf(n) : String(tag || "").trim();
  if (!n || !cur) { echo.textContent = ""; showEl(echo, false); return; }
  const ids = (alarmTagUsage()[cur] || []).filter(function (id) { return id !== n.node_id; });
  if (!ids.length) {
    echo.className = "alarm-echo";
    echo.textContent = "这句话目前只有本块在用。要让别的块算同一条报警，在那里填一样的内容，或点「已用过的 ▾」直接选它。";
  } else {
    echo.className = "alarm-echo alarm-echo-ok";
    echo.textContent = "还有 " + ids.map(function (id) { return "#" + id; }).join("、")
      + " 也是同一条报警 → Agent 会把它们合并，不会当成两条。";
  }
  showEl(echo, true);
}

// 关联动作：任何执行机构的第二步都可以指回前面那一步，算同一台设备。
// 仍写 flow.related_action_id。点数按连通分量合并，见 count_linked_executor_io。

function firstExecOf(node) {
  return (node && Array.isArray(node.executors) && node.executors.length) ? node.executors[0] : null;
}

function firstExecType(node) {
  const e = firstExecOf(node);
  return (e && e.type) ? e.type : "";
}

// 关联步的类型跟着链尾。链断了或自己就是链尾时，用自己存的类型。
function followedExecType(node) {
  const root = rootNodeOf(node);
  if (root && root !== node) {
    const rootType = firstExecType(root);
    if (rootType) return rootType;
  }
  return firstExecType(node);
}

function relatedActionTypeTag(node) {
  const t = followedExecType(node);
  if (!t) {
    // 检测步（状态反馈）没有执行机构是正常的 —— 它本来就是开关引用，不是"还没填"
    if (node && node.function === "status_feedback") return "检测开关";
    return "还没填执行机构";
  }
  return executorTypeText(t) || t;
}

// 一行文字描述某个执行机构，用于覆盖确认弹窗里做左右对比
function describeExec(e) {
  if (!e) return "（空）";
  const parts = [executorTypeText(e.type) || e.type || "未填类型"];
  if (e.device_id) parts.push("器件 " + e.device_id);
  if (e.model) parts.push(e.model);
  if (e.control_mode) parts.push(e.control_mode);
  return parts.join(" · ");
}

// 候选：画布上所有 step/branch 节点（排除自身）。
// 已填执行机构的排前面；当前这一步已经有类型时，同类型再靠前。
// 没填执行机构的也留在列表里，选中后由 applyRelatedAction 说明为什么不行。
// 已是关联步的（自己就挂在某台设备链上，如 #70 挂在 #67 下）不进候选 ——
// 选它跟选它的根是同一台设备，列出来只会多一条无关信息。
function relatedActionCandidates(selfId) {
  const selfType = followedExecType(findNode(selfId));
  return nodes.filter(function (x) {
    return x.node_id !== selfId && (x.type === "step" || x.type === "branch")
      && !isLinkedNode(x);
  }).sort(function (a, b) {
    function rank(node) {
      const t = followedExecType(node);
      if (!t) return 2;
      if (selfType && t === selfType) return 0;
      return 1;
    }
    const diff = rank(a) - rank(b);
    if (diff) return diff;
    return a.node_id - b.node_id;
  });
}

// 下拉候选 + 回填。是否显示整块由 refreshSignalSections 统一决定。
// 可搜索版：不再用原生 select —— 候选几十个时找一条要从头扫到尾。
// 现在 input 里输入「取袋」就只留含这两个字的候选；清空输入 = 全部候选。
function relatedOptionText(c) {
  return "#" + c.node_id + " " + (c.name || "") + "（" + relatedActionTypeTag(c) + "）";
}

function refreshRelatedActionSection() {
  const input = document.getElementById("related-action-input");
  if (!input) return;
  const n = findNode(selectedNodeId);
  if (!n) return;   // 无选中 → 整块被 refreshSignalSections 隐藏

  const flow = ensureFlow(n);
  const cur = flow.related_action_id;
  // 没在输入时才回填显示值，别打断用户正在敲的筛选字
  if (document.activeElement !== input) {
    input.value = (cur !== null && cur !== undefined) ? flowTargetLabel(cur) : "";
    input.setAttribute("data-picked", (cur !== null && cur !== undefined) ? String(cur) : "");
  }
  refreshRelatedActionHint(n);
}

// ---- 可搜索下拉（input + 自绘列表）的状态与交互 ----
let relatedListOpen = false;
let relatedActiveIdx = -1;   // 键盘 ↑↓ 的高亮行；-1 = 没有高亮

function relatedCandidatesForList(selfNode) {
  const items = [{ id: "", text: "无（不关联）" }];
  relatedActionCandidates(selfNode.node_id).forEach(function (c) {
    items.push({ id: String(c.node_id), text: relatedOptionText(c) });
  });
  return items;
}

function renderRelatedList(filter) {
  const list = document.getElementById("related-action-list");
  const n = findNode(selectedNodeId);
  if (!list || !n) return;
  const kw = (filter || "").trim().toLowerCase();
  const all = relatedCandidatesForList(n);
  const shown = kw ? all.filter(function (it) { return it.text.toLowerCase().includes(kw); }) : all;
  list.innerHTML = "";
  shown.forEach(function (it, i) {
    const div = document.createElement("div");
    div.className = "combo-item" + (i === relatedActiveIdx ? " active" : "");
    div.setAttribute("data-id", it.id);
    div.textContent = it.text;
    list.appendChild(div);
  });
  list.style.display = shown.length ? "block" : "none";
  relatedListOpen = shown.length > 0;
}

function closeRelatedList() {
  const list = document.getElementById("related-action-list");
  if (list) list.style.display = "none";
  relatedListOpen = false;
  relatedActiveIdx = -1;
}

function pickRelated(idStr) {
  closeRelatedList();
  const n = findNode(selectedNodeId);
  if (!n) return;
  if (idStr === "" || idStr === null) {
    clearRelatedAction(n);            // 取消 → 回滚由下面统一重渲染处理
    refreshSignalSections();          // 解除后信号角色 / 执行机构重新露出
    return;
  }
  applyRelatedAction(n, Number(idStr));
  refreshRelatedActionSection();      // 成功回填新值；失败则把输入框拨回真实值
}

function bindRelatedAction() {
  const input = document.getElementById("related-action-input");
  const list = document.getElementById("related-action-list");
  if (!input || !list) return;

  // focus / 点击 = 展开全部候选。注意别拿 input 里残留的当前值当筛选字 ——
  // 否则聚焦后列表只剩自己一条，没法马上选别的。全量展开 + 全选文本，输入即覆盖。
  input.addEventListener("focus", function () {
    relatedActiveIdx = -1;
    renderRelatedList("");
    input.select();
  });

  // 输入 = 关键字过滤（不分大小写，包含即中）
  input.addEventListener("input", function () {
    relatedActiveIdx = -1;
    renderRelatedList(input.value);
  });

  input.addEventListener("keydown", function (evt) {
    const rows = list.querySelectorAll(".combo-item");
    if (evt.key === "ArrowDown" || evt.key === "ArrowUp") {
      if (!relatedListOpen || !rows.length) return;
      evt.preventDefault();
      const delta = evt.key === "ArrowDown" ? 1 : -1;
      relatedActiveIdx = (relatedActiveIdx + delta + rows.length) % rows.length;
      rows.forEach(function (r, i) { r.classList.toggle("active", i === relatedActiveIdx); });
      const act = rows[relatedActiveIdx];
      if (act && act.scrollIntoView) act.scrollIntoView({ block: "nearest" });
    } else if (evt.key === "Enter") {
      if (!relatedListOpen) return;
      evt.preventDefault();
      const pick = rows[relatedActiveIdx >= 0 ? relatedActiveIdx : 0];
      if (pick) { input.value = pick.textContent; pickRelated(pick.getAttribute("data-id")); }
    } else if (evt.key === "Escape") {
      closeRelatedList();
      refreshRelatedActionSection();  // 输入框拨回真实值
    }
  });

  // mousedown 抢在 input blur 之前，避免列表还没收到 click 就被收起
  list.addEventListener("mousedown", function (evt) { evt.preventDefault(); });
  list.addEventListener("click", function (evt) {
    const item = evt.target.closest ? evt.target.closest(".combo-item") : null;
    if (!item) return;
    input.value = item.textContent;
    pickRelated(item.getAttribute("data-id"));
  });

  // 点面板其它地方收起；输入框失焦把显示值拨回真实值
  document.addEventListener("mousedown", function (evt) {
    if (!relatedListOpen) return;
    const combo = document.getElementById("related-combo");
    if (combo && !combo.contains(evt.target)) closeRelatedList();
  });
  input.addEventListener("blur", function () {
    // 延一拍：让列表点击先落地
    setTimeout(function () {
      if (!relatedListOpen) refreshRelatedActionSection();
    }, 120);
  });

  bindDirectionFields();
}

// 说明文案：没关联时讲怎么用；关联上了就写明是同一台设备
function refreshRelatedActionHint(n) {
  const hint = document.getElementById("related-action-hint");
  if (!hint) return;
  const cur = n && n.flow ? n.flow.related_action_id : null;

  if (cur === null || cur === undefined) {
    hint.className = "related-action-hint";
    hint.textContent = "选前面已经做过的一步。这一步和它算同一台设备，类型、型号、控制方式会跟着带过来。哪种执行机构都能选。";
    refreshInheritedDeviceName(n);
    return;
  }
  const ref = findNode(cur);
  const typeName = executorTypeText(followedExecType(n)) || "未填类型";
  hint.className = "related-action-hint hint-notice";
  // 检测复用：文案讲「同一个开关」，不提执行机构
  if (n.function === "status_feedback" && ref && ref.function === "status_feedback") {
    const first = (Array.isArray(ref.detections) && ref.detections[0]) || {};
    const alias = first.signal_alias || ref.name || "";
    hint.textContent = "检测与 #" + cur + (alias ? "「" + alias + "」" : "") + " 为同一个开关。同一路输入点只算一次，器件信息在前面的检测步填写，这里只显示。"
      + (ref ? "" : " 原来那一步已经不在了，请重新选，或改回「无」。");
    refreshInheritedDeviceName(n);
    return;
  }
  hint.textContent = "与 " + flowTargetLabel(cur) + " 为同一台（" + typeName + "）。器件名称在前面那一步填写，这里只显示。"
    + (ref ? "" : " 原来那一步已经不在了，请重新选，或改回「无」。");
  refreshInheritedDeviceName(n);
}

function refreshInheritedDeviceName(n) {
  const box = document.getElementById("inherited-device-name");
  const input = document.getElementById("inherited-device-name-input");
  if (!box) return;
  const linked = isLinkedNode(n);
  showEl(box, linked);
  if (!input || !linked) return;
  input.value = rootDeviceName(n);
}

function directionHintText(direction, offerStop) {
  if (direction === "same") return "再做一次。气缸、阀这类会直接用前面那一步的检测，输入点不重复算。";
  if (direction === "reverse") return "往回走。检测要自己填，输入点单独算。";
  if (direction === "home") return "回原点。伺服执行回原动作 —— 程序里是找原点的连续正反动作，由伺服/程序自己完成，这一步不另占输入输出点。要等「回原完成」另画一步检测。";
  if (direction === "stop") return "停下这台。不另占输入输出点，也不用再填位置、速度或检测。走速度的伺服会一直转到这一步才停。";
  if (offerStop) return "已关联的步骤必须选：再做一次、往回走、回原点，或者停止。";
  return "已关联的步骤必须选：再做一次，还是往回走。";
}

function samePositionValue(flag) {
  if (flag === true) return "yes";
  if (flag === false) return "no";
  return "";
}

// 回填动作方向 / 是否同一位置。显隐由 refreshSignalSections 按配置表决定。
function refreshDirectionFields(n) {
  const flow = n ? ensureFlow(n) : null;
  const dirEl = document.getElementById("action-direction");
  const posEl = document.getElementById("same-position");
  const hint = document.getElementById("action-direction-hint");
  const direction = flow ? flow.action_direction : "";
  const offerStop = refreshDirectionOptions(n, direction);
  if (dirEl && flow) flowSelectValue(dirEl, direction || "");
  if (posEl && flow) posEl.value = samePositionValue(flow.same_position);
  if (hint) hint.textContent = directionHintText(direction, offerStop);
}

// 还亮着的卡片先收进内存，再改显隐。藏了之后 syncItemsFromCards 不会从空 DOM 读回。
function flushLiveCards(n) {
  if (!n || cardPanelNodeId !== n.node_id) return;
  const rule = sectionRuleFor(n);
  if (rule.exec) syncItemsFromCards("exec", false);
  if (rule.det) syncItemsFromCards("detect", false);
}

// 选中一个关联节点 → 写关联 + 自动生成 function / executors。
// 返回 true 表示已生效；false 表示被拒绝（下拉需要回滚）。
function applyRelatedAction(n, refId) {
  const ref = findNode(refId);
  if (!ref) { showToast("关联失败：节点 #" + refId + " 不存在", "error"); return false; }

  const root = rootNodeOf(ref);
  const rootExec = firstExecOf(root);
  const refExec = (rootExec && rootExec.type) ? rootExec : firstExecOf(ref);
  if (!refExec || !refExec.type) {
    // 检测复用：被关联步是「状态反馈（检测）」且没有执行机构 —— 本步引用同一个开关。
    // 只写关联 + 信号角色，检测数据不复制：同一路输入点只在对端计一次，agent 不会算成两个开关。
    if (ref.function === "status_feedback" && n.type === "step") {
      if (firstExecType(n)) {
        showToast("这一步已经填了执行机构，跟检测开关不能算同一个东西。", "error");
        return false;
      }
      if (Array.isArray(n.detections) && n.detections.length) {
        const okOverwrite = window.confirm(
          "本步已经填了检测，关联到 #" + refId + " " + (ref.name || "") + " 后会以它为准（已填的检测清掉）。继续？"
        );
        if (!okOverwrite) return false;
      }
      const f = ensureFlow(n);
      f.related_action_id = refId;
      n.function = "status_feedback";
      n.detections = [];          // 引用式：本步不存检测数据，显示引用行
      f.action_direction = null;  // 检测复用没有方向概念
      cardPanelNodeId = null;
      refreshSignalSections();
      syncNodeAll(n.node_id);
      const first = (Array.isArray(ref.detections) && ref.detections[0]) || {};
      const alias = first.signal_alias || ref.name || "";
      setStatus("已关联检测 #" + refId + "：同一个开关，同一路输入点");
      showToast("已关联 #" + refId + " 的检测" + (alias ? "「" + alias + "」" : "") + "。同一个开关不重复计输入点，解除关联后可自己填。", "ok");
      return true;
    }
    showToast("#" + refId + " " + (ref.name || "") + " 还没填执行机构，没法当成同一台设备。", "error");
    return false;
  }

  if (refExec.type === "heater" && (n.type === "decision" || n.function === "status_feedback")) {
    const f = ensureFlow(n);
    f.related_action_id = refId;
    cardPanelNodeId = null;
    refreshSignalSections();
    syncNodeAll(n.node_id);
    setStatus("已关联加热 #" + refId + "：这一步等待温度到达");
    showToast("已关联 #" + refId + " " + (ref.name || "") + "。这里只显示等待温度到达，不另占输入点。", "ok");
    return true;
  }
  if (n.type === "decision") {
    showToast("判断要等温度到达时，请关联到加热。", "error");
    return false;
  }

  // 先把用户正在卡片里输入的内容收进模型，否则类型判断和下面的赋值都会用到旧值
  syncItemsFromCards("exec", false);

  const curType = firstExecType(n);
  if (curType && curType !== refExec.type) {
    showToast("只能关联同一种执行机构。这一步是「" + (executorTypeText(curType) || curType)
      + "」，#" + refId + " 是「" + (relatedActionTypeTag(ref) || refExec.type) + "」。", "error");
    return false;
  }

  const curExec = firstExecOf(n);
  const conflict = curExec && (
       (curExec.device_id && curExec.device_id !== refExec.device_id)
    || (curExec.model && curExec.model !== refExec.model)
    || (curExec.control_mode && curExec.control_mode !== refExec.control_mode)
  );
  if (conflict) {
    const msg = "本节点已有的器件数据与 #" + refId + " 不一致：\n\n"
      + "　本节点：" + describeExec(curExec) + "\n"
      + "　#" + refId + "：" + describeExec(refExec) + "\n\n"
      + "有关联节点，是否使用其属性？\n"
      + "（点「取消」将保持本节点现有数据，且不会建立关联）";
    if (!window.confirm(msg)) return false;
  }

  // 1) 写关联
  const f = ensureFlow(n);
  f.related_action_id = refId;

  // 2) 自动设信号角色
  n.function = "actuator_output";

  // 3) 复制同一器件的属性。device_id 必须带 —— 不带的话 BOM 会把同一个气缸算成两个器件。
  if (!Array.isArray(n.executors)) n.executors = [];
  if (!n.executors.length) n.executors.push(normalizeExecutorItem({}));
  const tgt = n.executors[0];
  tgt.type = refExec.type;
  tgt.model = refExec.model || "";
  tgt.control_mode = refExec.control_mode || "";
  tgt.device_id = refExec.device_id || "";
  tgt.parameters = clonePlain(refExec.parameters);
  if (refExec.io_config) tgt.io_config = clonePlain(refExec.io_config);
  else delete tgt.io_config;
  if (refExec.spec) tgt.spec = clonePlain(refExec.spec);
  else delete tgt.spec;

  // 4) 强制重建卡片：直接改模型而不重建 DOM 的话，DOM 还是旧值，
  //    下一次 collectExecutors 会把新值又覆盖回去。
  cardPanelNodeId = null;
  refreshSignalSections();
  // 一次请求把 function / executors / flow 一起写下去（不能拆成两个 PUT，见 syncNodeAll 注释）
  syncNodeAll(n.node_id);
  setStatus("已关联 #" + refId + "：这一步和它算同一台设备");
  showToast("已关联 #" + refId + " " + (ref.name || "") + "。两步算同一台设备，点位合在一起算。", "ok");
  return true;
}

// 解除关联（选回「无」）→ 确认后清空。
// 只摘关联指针，不动已填的 executors / function —— 用户可能打算改成自己手录。
function clearRelatedAction(n) {
  const f = ensureFlow(n);
  const cur = f.related_action_id;
  if (cur === null || cur === undefined) return true;

  const ok = window.confirm(
    "解除与 " + flowTargetLabel(cur) + " 的关联？\n\n"
    + "只会清掉这条关联（flow.related_action_id）。\n"
    + "本节点已填的信号角色与执行机构会保留，之后按手录处理。"
  );
  if (!ok) return false;

  f.related_action_id = null;
  syncNodeAll(n.node_id);
  setStatus("已解除关联，改为手录");
  showToast("已解除关联，信号角色与执行机构已保留。", "info");
  return true;
}

// 关联下拉 → 写回模型 → 同步。回填（refresh*）与监听注册分开，
// 否则每次 render() 都会往同一个 DOM 上重复挂监听，导致 PUT 被重复触发。
function bindDirectionFields() {
  const dirEl = document.getElementById("action-direction");
  const posEl = document.getElementById("same-position");
  if (dirEl) dirEl.addEventListener("change", function () {
    const n = findNode(selectedNodeId);
    if (!n) return;
    flushLiveCards(n);
    const f = ensureFlow(n);
    const picked = dirEl.value;
    f.action_direction = (picked === "same" || picked === "reverse" || picked === "stop" || picked === "home") ? picked : null;
    refreshSignalSections();
    refreshDirectionFields(n);
    debouncedFlowSync(n.node_id);
  });
  if (posEl) posEl.addEventListener("change", function () {
    const n = findNode(selectedNodeId);
    if (!n) return;
    flushLiveCards(n);
    const f = ensureFlow(n);
    if (posEl.value === "yes") f.same_position = true;
    else if (posEl.value === "no") f.same_position = false;
    else f.same_position = null;
    refreshSignalSections();
    debouncedFlowSync(n.node_id);
  });
}

// phase3-update2-018：原 upsertOutcome()（面板下拉选目标时同步 outcomes）已删除。
// 它的两个调用点就是被移除的「成功/失败→下一个节点」下拉；现在 outcomes 只由
// createConnection()（画布连线 / 「+ 连接节点」按钮）与 removeConnection() 维护。

// 500ms 防抖：把 flow（及随之变化的 outcomes）同步到后端
function debouncedFlowSync(nodeId) {
  clearTimeout(syncTimers[nodeId + "_flow"]);
  syncTimers[nodeId + "_flow"] = setTimeout(async function () {
    const n = findNode(nodeId);
    if (!n || !n.flow) return;
    try {
      const res = await fetch("/api/nodes/" + nodeId, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ flow: n.flow, outcomes: n.outcomes || [] })
      });
      if (res.ok) { setStatus("节点 #" + nodeId + " 的流程已自动保存"); scheduleFileWriteback(); }
    } catch (err) {
      /* 静默失败，不打断编辑体验 */
    }
  }, 500);
}

// phase3-update2-018：原「保存流程」按钮（saveFlow）已删除 ——
// 流程控制区每个控件都是 change/input 即 debouncedFlowSync，按钮纯属重复入口。

// 流程控制各控件 → 写回选中节点 → 防抖同步后端
function bindFlowBindings() {
  const section = document.getElementById("flow-section");
  if (!section) return;

  // phase3-update2-005 T009：entryEl（进入条件）已移除
  // phase3-update2-018：succEl / failEl（成功·失败→下一个节点）与其结果标签已移除，
  // 去向统一由连线写入（createConnection 直接改 flow.on_*_next_step + outcomes）。
  const actionEl = document.getElementById("flow-fail-action");
  const timeoutEl = document.getElementById("flow-timeout-ms");
  const retryEl = document.getElementById("flow-max-retry");

  // 取当前选中节点的 flow（顺带补齐默认值）
  function currentFlow() {
    const n = findNode(selectedNodeId);
    if (!n) return null;
    return { node: n, flow: ensureFlow(n) };
  }

  if (actionEl) actionEl.addEventListener("change", function () {
    const c = currentFlow();
    if (!c) return;
    c.flow.on_fail_action = FAIL_ACTIONS.indexOf(actionEl.value) >= 0 ? actionEl.value : "alarm_stop";
    debouncedFlowSync(c.node.node_id);
  });

  // T014 重构：关联动作下拉已挪到「信号角色」上方的 #related-action-section，
  // 由 refreshRelatedActionSection() / bindRelatedAction() 单独负责（含自动填充）。

  if (timeoutEl) {
    timeoutEl.addEventListener("input", function () {
      const c = currentFlow();
      if (!c) return;
      const v = parseInt(timeoutEl.value, 10);
      if (isNaN(v) || v <= 0) return; // 非法中间态：等失焦后再归一
      c.flow.timeout_ms = v;
      refreshDurationWarn(c.flow);
      debouncedFlowSync(c.node.node_id);
    });
    timeoutEl.addEventListener("blur", function () {
      const n = findNode(selectedNodeId);
      if (!n) return;
      const v = parseInt(timeoutEl.value, 10);
      if (isNaN(v) || v <= 0) timeoutEl.value = ensureFlow(n).timeout_ms;
      refreshDurationWarn(ensureFlow(n));
    });
  }

  const durationEl = document.getElementById("flow-duration-sec");
  if (durationEl) {
    durationEl.addEventListener("input", function () {
      const c = currentFlow();
      if (!c) return;
      const parsed = durationMsFromSecondsInput(durationEl.value);
      if (parsed === undefined) return;
      c.flow.duration_ms = parsed;
      refreshDurationWarn(c.flow);
      debouncedFlowSync(c.node.node_id);
      if (typeof renderAll === "function") renderAll(nodes, null, selectedNodeId, selectedConnection);
    });
    durationEl.addEventListener("blur", function () {
      const nodeId = Number(durationEl.dataset.nodeId);
      const n = findNode(isFinite(nodeId) ? nodeId : selectedNodeId);
      if (!n) return;
      const parsed = durationMsFromSecondsInput(durationEl.value);
      const f = ensureFlow(n);
      if (parsed !== undefined) f.duration_ms = parsed;
      if (selectedNodeId === n.node_id) {
        durationEl.value = durationSecondsText(f.duration_ms);
        refreshDurationWarn(f);
      }
      debouncedFlowSync(n.node_id);
      if (typeof renderAll === "function") renderAll(nodes, null, selectedNodeId, selectedConnection);
    });
  }

  // v1.4：decision 重试上限。空 → null（不限次）；非法中间态等失焦后再归一。
  if (retryEl) {
    retryEl.addEventListener("input", function () {
      const c = currentFlow();
      if (!c) return;
      if (retryEl.value.trim() === "") {   // 清空 = 不限次
        c.flow.max_retry_count = null;
        debouncedFlowSync(c.node.node_id);
        return;
      }
      const v = parseInt(retryEl.value, 10);
      if (isNaN(v) || v <= 0) return;      // 中间态（如刚敲下 "-"）：等失焦归一
      c.flow.max_retry_count = v;
      debouncedFlowSync(c.node.node_id);
    });
    retryEl.addEventListener("blur", function () {
      const n = findNode(selectedNodeId);
      if (!n) return;
      const v = ensureFlow(n).max_retry_count;
      retryEl.value = (v === null || v === undefined) ? "" : String(v);
    });
  }

  // v1.5：报警标识。自由文本（可手填），输入即写进模型、走 flow 的整体防抖同步。
  // 首尾空格无意义（标识是给 Agent 做等值比较的），模型里一律存 trim 后的值。
  const alarmEl = document.getElementById("flow-alarm-tag");
  if (alarmEl) {
    alarmEl.addEventListener("input", function () {
      const c = currentFlow();
      if (!c) return;
      c.flow.alarm_tag = alarmEl.value.trim();
      refreshAlarmEcho(c.node, c.flow.alarm_tag);   // 边打边更新「还有谁也用了这个标识」
      debouncedFlowSync(c.node.node_id);
    });
    alarmEl.addEventListener("blur", function () {
      const n = findNode(selectedNodeId);
      if (!n) return;
      const v = ensureFlow(n).alarm_tag;
      if (alarmEl.value !== v) alarmEl.value = v;   // 归一输入框显示，与模型保持一致
      refreshAlarmSection(n, n.flow);
    });
  }

  // 「已用过的 ▾」：把工程里出现过的标识列出来供直接选。
  // 用 mousedown + preventDefault —— click 会让输入框先失焦，候选列表就弹不出来了。
  const alarmPick = document.getElementById("flow-alarm-pick");
  if (alarmPick) {
    alarmPick.addEventListener("mousedown", function (evt) {
      evt.preventDefault();
      const inp = document.getElementById("flow-alarm-tag");
      if (!inp) return;
      const usage = alarmTagUsage();
      if (!Object.keys(usage).length) {
        setStatus("还没有任何节点填过报警标识 —— 先手填一个，之后这里就能直接选。");
        inp.focus();
        return;
      }
      inp.value = "";                     // 清空才能让 datalist 把所有已用过的标识都列出来
      if (typeof inp.showPicker === "function") {
        try { inp.showPicker(); return; } catch (e) { /* 不支持则退回聚焦 */ }
      }
      inp.focus();
    });
  }
}

// ====== BOM 物料清单（phase3-006；数据来源 phase3-update2-003 换成器件库）======
//
// 数据来源变了。以前是「遍历节点取 executor，再按型号去重」—— 一个气缸跨三步就抄三遍参数，
// 型号没填时还会被当成三个器件。现在：
//   ① 器件库 /api/devices —— 每条记录就是一个物理器件，quantity 直接是数量，不靠去重猜
//   ② 节点内联器件 —— executors[]/detections[] 里 device_id 为空但有内容的条目（没进库的一次性器件）
// 隐藏配套件（空开 / 接触器 / 变压器 / 转换开关 / 保险丝 / 继电器 / 端子）本来就不在这里，
// 由 Agent 按训练数据自动补（见 docs/PHASE4-INTEGRATION.md §4.1）。

// 执行器类型中文名，键与 core/schema.py 的 EXECUTOR_TYPES 一一对应
const EXECUTOR_TYPE_NAMES = {
  cylinder: "气缸",
  servo: "伺服",
  electric_actuator: "电动推杆",
  vacuum: "吸盘/真空",
  vfd: "变频电机",
  motor: "普通电机",
  heater: "加热",
  stepper: "步进",
  vibrator: "振动器",
  conveyor: "输送机",
  valve: "阀",
  indicator: "指示灯",
  emergency_stop: "急停",
  other: "其他"
};

const LEGACY_EXECUTOR_LABELS = {
  valve: "阀",
  indicator: "指示灯",
  emergency_stop: "急停"
};

// BOM 分组：顺序即展示顺序
const BOM_GROUPS = [
  { key: "field", title: "现场器件", hint: "参与流程的器件（来自器件库）" },
  { key: "system", title: "系统设备", hint: "HMI / PLC 这类不画进流程的设备（来自器件库）" },
  { key: "inline", title: "节点内联器件（未登记入库）", hint: "直接填在节点上、没有进器件库的器件" }
];

let bomNodes = [];    // 最近一次从 /api/nodes 拉到的节点
let bomDevices = [];  // 最近一次从 /api/devices 拉到的器件库
let bomRows = [];     // 最近一次渲染出的 BOM 明细行（导出 CSV 用）

function executorTypeText(t) {
  if (!t) return "";
  return EXECUTOR_TYPE_NAMES[t] || t;
}

// parameters 展平为「键:值, 键:值」
function paramSpecs(params) {
  const p = (params && typeof params === "object") ? params : {};
  return Object.keys(p).map(function (k) {
    return (PARAM_KEY_LABELS[k] || k) + ":" + p[k];
  }).join(", ");
}

// 器件库条目 → 规格描述（参数 + 控制模式 + 信号 + 备注）
function deviceSpecs(dev) {
  const parts = [];
  const ps = paramSpecs(dev.parameters);
  if (ps) parts.push(ps);
  if (dev.control_mode) parts.push("控制:" + dev.control_mode);
  if (dev.signal_alias) parts.push("别名:" + dev.signal_alias);
  if (dev.signal_type) parts.push("信号:" + dev.signal_type);
  if (dev.notes) parts.push(dev.notes);
  return parts.join(", ");
}

// 器件库条目 → BOM 行
function bomRowFromDevice(dev) {
  const q = (typeof dev.quantity === "number" && dev.quantity > 0) ? dev.quantity : 1;
  return {
    group: dev.category === "system" ? "system" : "field",
    name: dev.name || dev.device_id,
    type: executorTypeText(dev.type) || dev.type || "未指定",
    model: dev.model || "",
    specs: deviceSpecs(dev),
    count: q
  };
}

function inlineExecHasContent(e) {
  const p = (e && e.parameters && typeof e.parameters === "object") ? e.parameters : {};
  return !!(
    String((e && e.type) || "").trim() ||
    String((e && e.model) || "").trim() ||
    String((e && e.control_mode) || "").trim() ||
    Object.keys(p).length
  );
}

function inlineDetectHasContent(d) {
  if (
    String((d && d.type) || "").trim() ||
    String((d && d.part_model) || "").trim() ||
    String((d && d.signal_alias) || "").trim() ||
    String((d && d.signal_type) || "").trim()
  ) return true;
  for (let i = 0; i < DETECTION_DETAIL_FIELDS.length; i++) {
    if (String((d && d[DETECTION_DETAIL_FIELDS[i]]) || "").trim()) return true;
  }
  return false;
}

// 节点里的内联器件（没有 device_id 的）→ BOM 行
function bomRowsFromInline(node) {
  const out = [];
  const label = node.name || ("#" + node.node_id);

  (node.executors || []).forEach(function (e, i) {
    if (e && e.device_id) return;          // 引用了器件库 → 由器件库那条负责，不重复计
    if (!inlineExecHasContent(e)) return;
    const specs = [];
    const ps = paramSpecs(e.parameters);
    if (ps) specs.push(ps);
    if (e.control_mode) specs.push("控制:" + e.control_mode);
    out.push({
      group: "inline",
      name: label + " · 动作" + (i + 1),
      type: executorTypeText(e.type) || e.type || "未指定",
      model: e.model || "",
      specs: specs.join(", "),
      count: 1
    });
  });

  (node.detections || []).forEach(function (d, i) {
    if (d && d.device_id) return;
    if (!inlineDetectHasContent(d)) return;
    const specs = [];
    if (d.signal_alias) specs.push("别名:" + d.signal_alias);
    if (d.signal_type) specs.push("信号:" + d.signal_type);
    const detailText = detectionDetailText(d);
    if (detailText) specs.push(detailText);
    out.push({
      group: "inline",
      name: label + " · 反馈" + (i + 1),
      type: d.type || "未指定",
      model: d.part_model || "",
      specs: specs.join(", "),
      count: 1
    });
  });

  return out;
}

// 渲染 BOM 表格：分组标题行（含小计）+ 明细行
function renderBomTable() {
  const tbody = document.getElementById("bom-tbody");
  const summaryEl = document.getElementById("bom-summary");
  if (!tbody) return;

  tbody.innerHTML = "";
  bomRows = [];

  const all = bomDevices.map(bomRowFromDevice).concat(
    bomNodes.reduce(function (acc, n) { return acc.concat(bomRowsFromInline(n)); }, [])
  );

  if (!all.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.className = "bom-empty";
    td.colSpan = 6;
    td.textContent = "还没有可汇总的器件：请先在「器件库」登记，或直接在节点上填写器件";
    tr.appendChild(td);
    tbody.appendChild(tr);
  }

  let seq = 0;
  BOM_GROUPS.forEach(function (g) {
    const groupRows = all.filter(function (r) { return r.group === g.key; });
    if (!groupRows.length) return;

    const pieces = groupRows.reduce(function (s, r) { return s + r.count; }, 0);
    const headTr = document.createElement("tr");
    headTr.className = "bom-group-row";
    const headTd = document.createElement("td");
    headTd.colSpan = 6;
    headTd.textContent = g.title + "　小计：" + groupRows.length + " 条 / " + pieces + " 件";
    headTr.appendChild(headTd);
    tbody.appendChild(headTr);

    groupRows.forEach(function (r) {
      seq += 1;
      const row = { seq: seq, name: r.name, type: r.type, model: r.model, specs: r.specs, count: r.count };
      bomRows.push(row);

      const tr = document.createElement("tr");
      tr.className = "bom-row";
      [String(row.seq), row.name, row.type, row.model, row.specs, String(row.count)].forEach(function (text, i) {
        const td = document.createElement("td");
        td.textContent = text;
        if (i === 0 || i === 5) td.className = "bom-num";
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
  });

  if (summaryEl) {
    const pieces = all.reduce(function (s, r) { return s + r.count; }, 0);
    summaryEl.textContent = "器件库：" + bomDevices.length + " 条　明细：" + bomRows.length +
      " 行　合计：" + pieces + " 件　（隐藏配套件由 Agent 补）";
  }
}

// 拉取最新节点 + 器件库并重绘（打开面板 / 点「刷新」都走这里）
async function loadBomData() {
  const summaryEl = document.getElementById("bom-summary");
  const tbody = document.getElementById("bom-tbody");
  if (summaryEl) summaryEl.textContent = "正在加载…";
  // 先清掉上一次的表格：数据以本次请求为准，避免旧结果被当成最新数据
  if (tbody) tbody.innerHTML = "";
  bomRows = [];
  try {
    const res = await fetch("/api/nodes", { cache: "no-store" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const list = await res.json();
    bomNodes = (Array.isArray(list) ? list : []).map(normalizeNodeItems);

    const dres = await fetch("/api/devices", { cache: "no-store" });
    if (!dres.ok) throw new Error("HTTP " + dres.status);
    const dlist = await dres.json();
    bomDevices = (Array.isArray(dlist) ? dlist : []).map(normalizeDevice);

    renderBomTable();
  } catch (err) {
    bomNodes = [];
    bomDevices = [];
    renderBomTable();
    if (summaryEl) summaryEl.textContent = "加载失败：" + err.message;
  }
}

// 顶部「BOM 物料清单」按钮（index.html 内联 onclick 调用）
async function openBom() {
  const panel = document.getElementById("bom-panel");
  if (!panel) return;
  panel.style.display = "flex";
  await loadBomData();
}

function refreshBom() {
  loadBomData();
}

function closeBom() {
  const panel = document.getElementById("bom-panel");
  if (panel) panel.style.display = "none";
}

function isBomOpen() {
  const panel = document.getElementById("bom-panel");
  return !!(panel && panel.style.display === "flex");
}

function bomTimestamp() {
  const d = new Date();
  function p(v) { return (v < 10 ? "0" : "") + v; }
  return d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + "_" +
    p(d.getHours()) + p(d.getMinutes()) + p(d.getSeconds());
}

// CSV 单元格：含逗号/引号/换行时加引号包裹，内部引号翻倍
function bomCsvCell(v) {
  const s = (v === null || v === undefined) ? "" : String(v);
  if (/[",\r\n]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
  return s;
}

// 导出 CSV：UTF-8 with BOM（Excel 打开中文不乱码），浏览器原生 download
function exportBomCsv() {
  if (!bomRows.length) {
    setStatus("BOM 为空，无可导出的内容");
    return;
  }
  const lines = [["序号", "名称", "类型", "型号", "规格", "数量"].map(bomCsvCell).join(",")];
  bomRows.forEach(function (r) {
    lines.push([r.seq, r.name, r.type, r.model, r.specs, r.count].map(bomCsvCell).join(","));
  });

  const blob = new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "BOM_" + bomTimestamp() + ".csv";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(function () { URL.revokeObjectURL(url); }, 0);
  setStatus("已导出 BOM：" + a.download + "（" + bomRows.length + " 条）");
}

// 「打开…」拿到的可写句柄。文件选择器兜底路径拿不到句柄，此时为 null，
// 「保存」会退回「另存为…」。新建成功后清空，避免把空白工程写回旧文件。
let openedFileHandle = null;

// ---------- 工程文件直写（不再反复弹「另存为」） ----------
// 句柄存进 IndexedDB：页面刷新后还能恢复，不用重新选一次文件。
// 自动写回只在权限仍为 granted 时进行；需要重新授权时等用户点「保存」借手势请求。
let fileWritebackTimer = null;
let fileWritebackBusy = false;

function idbOpen() {
  return new Promise(function (resolve) {
    try {
      const req = indexedDB.open("flowtool-fs", 1);
      req.onupgradeneeded = function () { req.result.createObjectStore("kv"); };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { resolve(null); };
    } catch (err) { resolve(null); }
  });
}

async function idbSet(key, val) {
  const db = await idbOpen();
  if (!db) return;
  await new Promise(function (res) {
    try {
      const tx = db.transaction("kv", "readwrite");
      tx.objectStore("kv").put(val, key);
      tx.oncomplete = res;
      tx.onerror = res;
    } catch (err) { res(); }
  });
}

async function idbGet(key) {
  const db = await idbOpen();
  if (!db) return null;
  return new Promise(function (res) {
    try {
      const tx = db.transaction("kv", "readonly");
      const rq = tx.objectStore("kv").get(key);
      rq.onsuccess = function () { res(rq.result || null); };
      rq.onerror = function () { res(null); };
    } catch (err) { res(null); }
  });
}

async function rememberProjectFile(handle) {
  openedFileHandle = handle || null;
  await idbSet("projectFile", handle || null);
}

// 页面启动：把上次记住的工程文件句柄捞回来
async function restoreOpenedFileHandle() {
  try {
    const h = await idbGet("projectFile");
    if (!h || typeof h.createWritable !== "function") return;
    openedFileHandle = h;
    let perm = "granted";
    if (typeof h.queryPermission === "function") {
      perm = await h.queryPermission({ mode: "readwrite" });
    }
    setStatus("已恢复工程文件：" + (h.name || "未命名")
      + (perm === "granted" ? " —— 编辑会自动写回这个文件" : " —— 点一次「保存」重新授权后自动写回"));
  } catch (err) { /* 恢复不了就当没有 */ }
}

// 自动保存（字段 PUT）成功后调这里：2.5 秒防抖，把整个工程写回记住的文件。
// 写失败静默（状态栏留了线索），绝不打断编辑。
function scheduleFileWriteback() {
  if (!openedFileHandle) return;
  clearTimeout(fileWritebackTimer);
  fileWritebackTimer = setTimeout(tryAutoWriteback, 2500);
}

async function tryAutoWriteback() {
  const handle = openedFileHandle;
  if (!handle || fileWritebackBusy) return;
  try {
    if (typeof handle.queryPermission === "function") {
      const perm = await handle.queryPermission({ mode: "readwrite" });
      if (perm !== "granted") {
        setStatus("工程文件 " + (handle.name || "") + " 需要重新授权：点一次「保存」即可");
        return;
      }
    }
    fileWritebackBusy = true;
    await flushPendingProjectFields();
    const output = await assembleExportPayload();
    await writeExportToHandle(handle, output);
    setStatus("已自动保存到工程文件：" + (handle.name || "未命名")
      + "（节点 " + output.nodes.length + " / 器件 " + output.devices.length + "）");
  } catch (err) {
    /* 静默失败：服务器 data/ 里始终有完整数据，文件写不进去不打断编辑 */
  } finally {
    fileWritebackBusy = false;
  }
}

const PROJECT_FILE_TYPES = [{
  description: "流程图工程文件",
  accept: { "application/json": [".json"] }
}];

// T011：导出完整流程 JSON
// 从服务器拉最新状态（一次拿全，避免分别取时数据不同步），组装后触发浏览器下载。
// phase3-update2-009：另存为 —— 优先弹系统「另存为」对话框（用户可自选文件夹），
// 浏览器不支持时退回普通下载。
//
// 关键顺序：showSaveFilePicker() 必须在"用户点击"的同一轮里调用。
// 一旦先 await fetch 再弹框，浏览器会认为这不再是用户操作，直接抛 SecurityError。
// 所以流程是：点击 → 先弹框选路径 → 再取数据 → 写进去。
async function exportProjectJSON() {
  const suggested = exportFilename(currentProjectMeta());

  let handle = null;
  if (typeof window.showSaveFilePicker === "function") {
    try {
      handle = await window.showSaveFilePicker({
        suggestedName: suggested,
        types: PROJECT_FILE_TYPES
      });
    } catch (err) {
      if (err && err.name === "AbortError") {
        setStatus("已取消另存为");
        return;
      }
      handle = null; // 其它异常 → 退回浏览器下载
    }
  }

  let output;
  try {
    await flushPendingProjectFields();
    output = await assembleExportPayload();
  } catch (err) {
    setStatus("另存为失败：无法读取项目数据（" + err.message + "）");
    return;
  }

  const filename = exportFilename(output.project);

  if (handle) {
    try {
      await writeExportToHandle(handle, output);
      // 记住句柄：下次「保存」直接写这个文件，不再弹「另存为」
      await rememberProjectFile(handle);
      setStatus("已另存为：" + handle.name + "（节点 " + output.nodes.length + " / 器件 " + output.devices.length + "）。之后编辑会自动写回这个文件。");
      return;
    } catch (err) {
      setStatus("写文件失败：" + err.message + "，已改用浏览器下载");
    }
  }

  downloadExport(output, filename);
  setStatus("已导出：" + filename + "（节点 " + output.nodes.length + " / 器件 " + output.devices.length + "）");
}

// 「保存」：有「打开…」留下的可写句柄就写回原文件，否则走「另存为…」。
// 无句柄时必须立刻调用 exportProjectJSON，才能保住用户点击、弹出另存为对话框。
async function saveOpenedProject() {
  const handle = openedFileHandle;
  if (!handle || typeof handle.createWritable !== "function") {
    return exportProjectJSON();
  }
  try {
    if (!(await ensureHandleWritable(handle))) {
      setStatus("无法写回原文件，已改为另存为");
      return exportProjectJSON();
    }
  } catch (err) {
    if (err && (err.name === "AbortError" || err.name === "NotAllowedError")) {
      setStatus("已取消保存");
      return;
    }
    setStatus("无法写回原文件，已改为另存为");
    return exportProjectJSON();
  }

  let output;
  try {
    await flushPendingProjectFields();
    output = await assembleExportPayload();
  } catch (err) {
    setStatus("保存失败：无法读取项目数据（" + err.message + "）");
    return;
  }

  try {
    await writeExportToHandle(handle, output);
    const name = handle.name || "当前文件";
    setStatus("已保存：" + name + "（节点 " + output.nodes.length + " / 器件 " + output.devices.length + "）");
  } catch (err) {
    if (err && (err.name === "AbortError" || err.name === "NotAllowedError")) {
      setStatus("已取消保存");
      return;
    }
    setStatus("写回原文件失败：" + err.message + "，已改为另存为");
    return exportProjectJSON();
  }
}

async function assembleExportPayload() {
  const res = await fetch("/api/project", { cache: "no-store" });
  if (!res.ok) throw new Error("HTTP " + res.status);
  const project = await res.json();
  return {
    schema_version: SCHEMA_VERSION,
    project: project.project || {},
    devices: Array.isArray(project.devices) ? project.devices : [],
    nodes: Array.isArray(project.nodes) ? project.nodes : []
  };
}

async function writeExportToHandle(handle, output) {
  const text = JSON.stringify(output, null, 2);
  const writable = await handle.createWritable();
  await writable.write(new Blob([text], { type: "application/json" }));
  await writable.close();
}

function downloadExport(output, filename) {
  const text = JSON.stringify(output, null, 2);
  const blob = new Blob([text], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(function () { URL.revokeObjectURL(url); }, 0);
}

async function ensureHandleWritable(handle) {
  try {
    if (typeof handle.queryPermission !== "function") return true;
    let perm = await handle.queryPermission({ mode: "readwrite" });
    if (perm !== "granted" && typeof handle.requestPermission === "function") {
      perm = await handle.requestPermission({ mode: "readwrite" });
    }
    if (perm !== "granted") {
      const denied = new Error("write permission denied");
      denied.name = "NotAllowedError";
      throw denied;
    }
    return true;
  } catch (err) {
    if (err && (err.name === "AbortError" || err.name === "NotAllowedError")) throw err;
    return false;
  }
}

function blankProjectPayload() {
  return {
    schema_version: SCHEMA_VERSION,
    project: {},
    devices: [],
    nodes: [],
    manual_additions: []
  };
}

// 项目名称三个框有 800ms 防抖。覆盖工程前先停掉，避免旧名字写回新工程。
function cancelPendingProjectSave() {
  if (projectSaveTimer) {
    clearTimeout(projectSaveTimer);
    projectSaveTimer = null;
  }
}

async function flushPendingProjectFields() {
  if (!projectSaveTimer) return;
  clearTimeout(projectSaveTimer);
  projectSaveTimer = null;
  await saveProject({ silent: true });
}

// 前端当前的项目名 / 设备名（用于生成「另存为」的默认文件名）
function currentProjectMeta() {
  return {
    name: inputValue("proj-name"),
    equipment_name: inputValue("proj-equipment")
  };
}

// 「打开…」：优先用文件系统句柄（之后「保存」能写回同一文件），不支持时用隐藏的文件选择器。
// showOpenFilePicker 必须在用户点击的同一轮里调用。
async function openProjectFile() {
  if (typeof window.showOpenFilePicker === "function") {
    let handle = null;
    try {
      const handles = await window.showOpenFilePicker({
        multiple: false,
        types: PROJECT_FILE_TYPES
      });
      handle = handles && handles[0];
    } catch (err) {
      if (err && err.name === "AbortError") {
        setStatus("已取消打开");
        return;
      }
      handle = null;
    }
    if (handle) {
      try {
        const file = await handle.getFile();
        const imported = await importChosenFile(file);
        if (imported) {
          await rememberProjectFile(handle);   // 打开后保存/自动保存都直写这个文件
        }
      } catch (err) {
        setStatus("打开失败：" + err.message);
      }
      return;
    }
  }

  const inp = document.getElementById("file-open");
  if (!inp) return;
  inp.value = ""; // 清空，允许连续打开同一个文件
  inp.click();
}

// 「打开…」选中文件后：整体覆盖当前工程（覆盖前服务器会自动快照一份）
async function onOpenFileChosen(evt) {
  const input = evt.target;
  const file = input.files && input.files[0];
  if (!file) return;
  const imported = await importChosenFile(file);
  // 文件选择器兜底路径拿不到可写句柄 → 清掉记住的句柄，保存时重新选一次
  if (imported) await rememberProjectFile(null);
}

async function importChosenFile(file) {
  let data;
  try {
    data = JSON.parse(await file.text());
  } catch (err) {
    setStatus("打开失败：" + file.name + " 不是合法的 JSON 文件");
    return false;
  }
  if (!data || typeof data !== "object" || !Array.isArray(data.nodes)) {
    setStatus("打开失败：" + file.name + " 结构不对（缺少 nodes 数组）");
    return false;
  }

  const nodeCount = data.nodes.length;
  const devCount = Array.isArray(data.devices) ? data.devices.length : 0;
  const ok = window.confirm(
    "打开「" + file.name + "」会用文件里的内容整体替换当前工程。\n\n" +
    "文件内容：节点 " + nodeCount + " 个、器件 " + devCount + " 个\n" +
    "当前工程：节点 " + nodes.length + " 个\n\n" +
    "当前工程会先自动备份一份（data/backups/），确定继续吗？"
  );
  if (!ok) {
    setStatus("已取消打开");
    return false;
  }

  try {
    const result = await postProjectImport(data);
    await reloadImportedEditor();
    setStatus("已打开：" + file.name + "（节点 " + nodeCount + " / 器件 " + devCount + "）"
      + (result.backup ? "，原工程已备份为 " + result.backup : ""));
    return true;
  } catch (err) {
    debouncedSaveProject();
    setStatus("打开失败：" + err.message);
    return false;
  }
}

// 「新建」：确认后用空工程覆盖当前工程。/api/import 会先快照再清空。
async function newBlankProject() {
  const ok = window.confirm(
    "新建会清空当前工程，回到空白画布。\n\n" +
    "当前工程：节点 " + nodes.length + " 个\n\n" +
    "当前工程会先自动备份一份（data/backups/），确定继续吗？"
  );
  if (!ok) {
    setStatus("已取消新建");
    return;
  }

  try {
    const result = await postProjectImport(blankProjectPayload());
    await rememberProjectFile(null);   // 新建空白工程：不写回旧文件
    await reloadImportedEditor();
    setStatus("已新建空白工程"
      + (result.backup ? "，原工程已备份为 " + result.backup : ""));
  } catch (err) {
    debouncedSaveProject();
    setStatus("新建失败：" + err.message);
  }
}

async function postProjectImport(data) {
  cancelPendingProjectSave();
  const res = await fetch("/api/import", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data)
  });
  const result = await res.json();
  if (!res.ok) throw new Error(result.error || ("HTTP " + res.status));
  return result;
}

async function reloadImportedEditor() {
  selectedNodeId = null;
  selectedConnection = null;
  await loadProjectInfo();
  await loadNodes();
  if (typeof loadDevices === "function") await loadDevices();
  render();
}

// 绑定「打开…」的文件选择器
function bindFileOpen() {
  const inp = document.getElementById("file-open");
  if (inp) inp.addEventListener("change", onOpenFileChosen);
}

// 拼导出文件名：项目名_设备名_流程图.json
// 逐段裁剪：跳过空字段（避免出现 "名称__流程图.json" 这种双下划线），
// 并把 Windows 文件名非法字符替换成下划线（否则下载会被系统拒绝或改名）。
function exportFilename(project) {
  const clean = function (s) {
    return String(s == null ? "" : s)
      .replace(/[\\/:*?"<>|]/g, "_")
      .replace(/\s+/g, " ")
      .trim();
  };
  const parts = [clean(project.name), clean(project.equipment_name)].filter(function (p) { return p; });
  if (!parts.length) parts.push("未命名");
  parts.push("流程图");
  return parts.join("_") + ".json";
}

function bindBom() {
  const panel = document.getElementById("bom-panel");
  if (!panel) return;
  // 点击遮罩空白处关闭（点对话框内部不关闭）
  panel.addEventListener("mousedown", function (evt) {
    if (evt.target === panel) closeBom();
  });
  const refreshBtn = document.getElementById("btn-bom-refresh");
  if (refreshBtn) refreshBtn.addEventListener("mousedown", function (evt) { evt.preventDefault(); });
}

// ====== 信号角色 / 器件卡片列表 / 器件库（phase3-update2-003）======
//
// 数据落点：
//   node.function      信号角色（固定枚举，DO/DI 的判定依据）
//   node.executors[]   执行动作列表 —— 一个节点可以有多个并行动作（「吸真空 + 加热」）
//   node.detections[]  反馈回路列表 —— 与执行侧对称
//   /api/devices       器件库，节点用 device_id 引用它
//
// 兼容：node.executor / node.detection 是**后端维护的镜像**（= 数组首元素），前端不读也不写。
// 引用器件库的条目，字段仍会写进节点 JSON（由器件库解析后填入）—— 让节点自足、
// 也让只认 v1.0 结构的旧解析器仍能读到 executor.type。

// ---------------------------------------------------------------- 常量

// 执行器类型候选：[值, 显示文本]。CUSTOM_TYPE_VALUE 是 UI 哨兵，不写进数据。
const EXECUTOR_TYPE_OPTIONS = [
  ["", "（未选择）"],
  ["cylinder", "气缸"],
  ["servo", "伺服"],
  ["electric_actuator", "电动推杆"],
  ["vacuum", "吸盘/真空"],
  ["vfd", "变频电机"],
  ["motor", "普通电机"],
  ["heater", "加热"],
  ["stepper", "步进"],
  ["vibrator", "振动器"],
  ["conveyor", "输送机"],
  ["其他", "其他（自定义）"]
];

const NEW_TYPE_VALUE = "__new_type__";
const CYLINDER_END_DEFAULT = { extend: "伸出", retract: "缩回" };
const CYLINDER_END_ALIASES = {
  extend: ["伸出", "下降", "前进", "推出"],
  retract: ["缩回", "上升", "后退", "收回"]
};
const CYLINDER_END_STRIP = [
  "伸出", "缩回", "上升", "下降", "前进", "后退", "推出", "收回",
  "打开", "关闭", "夹紧", "松开"
];

// 选了类型以后，卡片上只留跟这个类型有关的格子。没写的都藏起来，数据仍留在节点上。
const EXEC_CARD_RULES = {
  cylinder: { model: "型号", control: true, ends: true, spec: ["end_a_name", "end_b_name"] },
  servo: {
    model: "驱动器型号",
    io: true,
    spec: ["has_brake"],
    hint: "带刹车时，抱闸继电器由驱动器自己的抱闸输出控制，不另占 PLC 的输入或输出。"
  },
  electric_actuator: { model: "型号", spec: ["controller_model", "actuator_mode"], io: true },
  vacuum: {
    model: "型号",
    spec: ["vacuum_detect", "vacuum_break_mode"],
    hint: "吸盘自带破真空占 2 个输出。单独的破真空阀只占 1 个输出。真空检测占 1 个输入。"
  },
  vfd: { spec: ["power", "speed_mode", "reversible", "fault_signal"] },
  motor: { spec: ["power", "direction_mode", "thermal_relay"] },
  heater: {
    spec: ["power", "voltage", "temp_control", "temp_reached"],
    hint: "控温方式选温控表时，表自己投切固态继电器，不占输出。选 PLC 时占 1 个输出去驱动固态继电器。勾上温度到达信号占 1 个输入。"
  },
  stepper: { model: "驱动器型号", spec: ["home"], hint: "脉冲和方向各占一个输出，发脉冲的那个是高速输出。" },
  vibrator: { spec: ["power", "speed_adjust"] },
  conveyor: { model: "型号" },
  valve: { model: "型号", control: true, legacy: true },
  indicator: { model: "型号", legacy: true },
  emergency_stop: { model: "型号", legacy: true }
};

const DETECTION_TYPE_OPTIONS = [
  ["", "（未选择）"],
  ["磁性开关", "磁性开关"],
  ["光电传感器", "光电传感器"],
  ["接近开关", "接近开关"],
  ["压力", "压力 / 真空"],
  ["温度", "温度"],
  ["称重", "称重"],
  ["料位", "料位"],
  ["编码器", "编码器"],
  ["其他", "其他（自定义）"]
];

// 与 core/schema.py 的 DETECTION_DETAIL_KEYS / 迁移表同一份。输出默认 NPN，不单列字段。
const DETECTION_DETAIL_FIELDS = [
  "measured_object", "photo_method", "detect_distance", "sensor_size",
  "pressure_sign", "pressure_form", "range_text", "temp_sensor_kind",
  "sensor_count", "weigh_readout", "level_method", "pulses_per_rev"
];

const DETECTION_FIELDS_BY_TYPE = {
  "光电传感器": ["measured_object", "photo_method", "detect_distance"],
  "接近开关": ["measured_object", "detect_distance", "sensor_size"],
  "磁性开关": ["measured_object"],
  "压力": ["measured_object", "pressure_sign", "pressure_form", "range_text"],
  "温度": ["measured_object", "temp_sensor_kind", "heater_unit_count", "unit_power_w"],
  "称重": ["measured_object", "range_text", "sensor_count", "weigh_readout"],
  "料位": ["measured_object", "level_method"],
  "编码器": ["measured_object", "pulses_per_rev"]
};

const DETECTION_TYPE_MIGRATION = {
  "压力开关": { type: "压力", defaults: { pressure_form: "开关" } },
  "气压表": { type: "压力", defaults: { pressure_form: "带显示的表", pressure_sign: "正压" } },
  "真空表": { type: "压力", defaults: { pressure_form: "带显示的表", pressure_sign: "负压" } },
  "压力表": { type: "压力", defaults: { pressure_form: "带显示的表" } },
  "温度传感器": { type: "温度", defaults: {} },
  "温控表": { type: "温度", defaults: {} }
};

const SENSOR_EXECUTOR_TYPES = { "温控表": true, "气压表": true, "光电传感器": true };

const DETECTION_DETAIL_LABELS = {
  measured_object: "被测物",
  photo_method: "检测方式",
  detect_distance: "检测距离",
  sensor_size: "尺寸",
  pressure_sign: "正压/负压",
  pressure_form: "形式",
  range_text: "量程",
  temp_sensor_kind: "传感器种类",
  heater_unit_count: "加热单元数量",
  unit_power_w: "单根功率(W)",
  sensor_count: "传感器数量",
  weigh_readout: "读出方式",
  level_method: "检测方式",
  pulses_per_rev: "每圈脉冲数"
};

const CONTROL_MODE_OPTIONS = [
  ["", "（不适用）"],
  ["单电控", "单电控"],
  ["双电控", "双电控"],
  ["脉冲控制", "脉冲控制"],
  ["继电器输出", "继电器输出"],
  ["其他", "其他"]
];

const DETECTION_SIGNAL_TYPE_OPTIONS = [
  ["", "（不限）"],
  ["DI常开", "DI 常开"],
  ["DI常闭", "DI 常闭"],
  ["AI模拟量", "AI 模拟量"],
  ["DI脉冲", "DI 脉冲"],
  ["其他", "其他"]
];

const PHOTO_METHOD_OPTIONS = [
  ["", "（未选择）"],
  ["对射", "对射"],
  ["漫反射", "漫反射"],
  ["反射板", "反射板"],
  ["背景抑制", "背景抑制"],
  ["其他", "其他"]
];

const PRESSURE_SIGN_OPTIONS = [
  ["", "（未选择）"],
  ["正压", "正压"],
  ["负压", "负压"]
];

const PRESSURE_FORM_OPTIONS = [
  ["", "（未选择）"],
  ["开关", "开关"],
  ["带显示的表", "带显示的表"]
];

const TEMP_KIND_OPTIONS = [
  ["", "（未选择）"],
  ["K", "K"],
  ["J", "J"],
  ["T", "T"],
  ["E", "E"],
  ["S", "S"],
  ["PT100", "PT100"],
  ["PT1000", "PT1000"],
  ["其他", "其他"]
];

const LEVEL_METHOD_OPTIONS = [
  ["", "（未选择）"],
  ["阻旋", "阻旋"],
  ["电容", "电容"],
  ["音叉", "音叉"],
  ["其他", "其他"]
];

const WEIGH_READOUT_OPTIONS = [
  ["", "（未选择）"],
  ["仪表", "仪表"],
  ["模块", "模块"]
];

const DETECTION_FIELD_SPEC = {
  measured_object: { label: "被测物", placeholder: "如 编织袋 / 大米 / 气缸活塞" },
  photo_method: { label: "检测方式", options: PHOTO_METHOD_OPTIONS },
  detect_distance: { label: "检测距离", placeholder: "如 100mm" },
  sensor_size: { label: "尺寸", placeholder: "如 M8 / M12 / M18" },
  pressure_sign: { label: "正压/负压", options: PRESSURE_SIGN_OPTIONS },
  pressure_form: { label: "形式", options: PRESSURE_FORM_OPTIONS },
  range_text: { label: "量程", placeholder: "如 0~1MPa / 0~50kg" },
  temp_sensor_kind: { label: "传感器种类", options: TEMP_KIND_OPTIONS },
  sensor_count: { label: "传感器数量", placeholder: "如 4" },
  weigh_readout: { label: "读出方式", options: WEIGH_READOUT_OPTIONS },
  level_method: { label: "检测方式", options: LEVEL_METHOD_OPTIONS },
  pulses_per_rev: { label: "每圈脉冲数", placeholder: "如 1000" }
};

const DEVICE_CATEGORY_OPTIONS = [
  ["field", "现场器件"],
  ["system", "系统设备"]
];
const DEVICE_CATEGORY_NAMES = { field: "现场器件", system: "系统设备" };

// 「其他（自定义）」在 select 中的取值：只是 UI 哨兵，不写进数据（自由文本才算真实类型）
const CUSTOM_TYPE_VALUE = "其他";

// executor.parameters 按类型的参考字段（与 docs/SCHEMA.md 一致，非强制）
// 只列电气侧字段。机械尺寸一律不预设 —— 气缸只填 model + control_mode，
// 缸径/行程等由 Agent 按型号去 parts.db 查（见 PHASE4-INTEGRATION.md §五）。
// 气缸刻意不在表内：走「自由键值对」分支，parameters 仍是开放容器。
const EXECUTOR_PARAM_FIELDS = {
  servo: ["distance_mm", "speed_mms", "encoder_ppr"],
  conveyor: ["speed_mms", "width_mm"],
  valve: ["port_count", "voltage"],
  indicator: ["color", "voltage"],
  emergency_stop: ["contacts", "wiring"]
};

// 仍用「控制模式」下拉的类型。伺服改走「伺服控制方式」勾选，不再用这张下拉。
const CONTROL_MODE_TYPES = ["cylinder", "valve"];

// 自定义类型登记的 localStorage key（带项目前缀，避免与其他页面互相污染）
const STORE_KEY_EXEC_TYPES = "efl.customExecutorTypes";
const STORE_KEY_DETECT_TYPES = "efl.customDetectionTypes";

// 参数键 → 中文标签。stroke_mm / bore_mm 仅为**兼容旧数据回显**保留
// （T013 后不再预设输入框；老工程文件里若已有这两个键，summary 仍显示中文名而非裸键）。
const PARAM_KEY_LABELS = {
  stroke_mm: "行程(mm)", bore_mm: "缸径(mm)",
  distance_mm: "距离(mm)", speed_mms: "速度(mm/s)", encoder_ppr: "分辨率(ppr)",
  width_mm: "宽度(mm)", port_count: "位数", voltage: "电压",
  color: "颜色", contacts: "触点数", wiring: "接线方式"
};

/* ---------------- 按角色筛选录入区（phase3-update2-001） ----------------
 * 各信号角色「推荐」显示哪些录入区。仅 type==="step" 时生效。
 *   exec   = 执行机构区    detect = 检测元件区
 *   simple = 检测元件简化版（隐藏「信号别名」行）
 * 注意：这只是「推荐值」，实际显示还要 OR 上「该区已有数据」——见 sectionRuleFor()。
 */
// phase3-update2-004：actuator_output 放开 detect —— 大多数执行动作都带配套反馈
//（如「气缸伸出 → 伸出到位检测」），只给 DO 会让配套 DI 无处可填。
// 注意：这会让 actuator_output 与 other 的规则完全一致，规则表只剩 safety_input 一个特例。
const FUNCTION_SECTION_RULES = {
  actuator_output: { exec: true,  detect: true,  simple: false },
  status_feedback: { exec: false, detect: true,  simple: false },
  safety_input:    { exec: false, detect: true,  simple: true  },
  operator_action: { exec: false, detect: false, simple: false },
  alarm_output:    { exec: true,  detect: false, simple: false },
  // v1.6：报警提示 —— 纯参考信息，不配器件（与「人工操作（通讯）」同款干净版式）。
  // 它隐含「不占物理 IO」，所以不露执行机构区，免得让人以为要接灯/蜂鸣器。
  alarm_notice:    { exec: false, detect: false, simple: false },
  other:           { exec: true,  detect: true,  simple: false }
};

// 同方向时还要问「是否同一位置」的执行机构。和 core/schema.py 的 CHECKLIST_IO_TYPES 同一份。
// 新增勾选类：这里加一行。没写进来的类型（气缸、阀，以及以后新加的普通执行机构）同方向直接沿用检测。
const POSITION_QUESTION_TYPES = {
  servo: true,
  electric_actuator: true
};

// 关联后动作方向可以选「停止」的类型。气缸、阀不在这里，下拉里就没有停止。
const STOP_DIRECTION_TYPES = {
  servo: true,
  electric_actuator: true
};

// 要填「运行方式」的执行机构。和上面那份一样：加一种类型就加一行。目前只有伺服。
const MOTION_TYPES = {
  servo: true
};

// 纯流程结构节点：只描述流程走向，不承载物理器件
const STRUCTURE_NODE_TYPES = ["merge", "branch", "end"];

// function → IO 方向（依据 docs/PHASE4-INTEGRATION.md §2.4）
// phase3-update2-005 T008：operator_action 从「DI / 消耗输入」改为「通讯 / HMI 软触发」。
// 原标注会让 Phase 4 把它当成一个真实的物理输入点去占PLC DI 通道，
// 但 HMI 按钮走的是通讯，不占物理 IO。三档：DO / DI / 通讯。
const FUNCTION_IO = {
  actuator_output: { dir: "DO", text: "产生输出" },
  alarm_output:    { dir: "DO", text: "产生输出" },
  status_feedback: { dir: "DI", text: "消耗输入" },
  safety_input:    { dir: "DI", text: "消耗输入" },
  operator_action: { dir: "通讯", text: "HMI 软触发 · 不占物理 IO" },
  // v1.6：报警提示 —— 第四档。与「通讯」同为不占点，但语义不同：
  // 通讯说的是「走 HMI 不走硬线」，提示说的是「这条报警只是给 Agent 的参考信息」。
  alarm_notice:    { dir: "提示", text: "参考信息 · 不占物理 IO" }
};

// ---------------------------------------------------------------- 基础小工具

function el(id) {
  return document.getElementById(id);
}

function showEl(node, visible) {
  if (node) node.style.display = visible ? "block" : "none";
}

function inputValue(id, doTrim) {
  const e = el(id);
  if (!e || e.value === null || e.value === undefined) return "";
  const v = String(e.value);
  return doTrim === false ? v : v.trim();
}

// 下拉回显：值不在选项里时补一个临时 option 原样显示，避免旧数据被静默清空
function setSelectValue(selectEl, raw) {
  if (!selectEl) return;
  const val = (raw === null || raw === undefined) ? "" : String(raw);
  if (val === "") { selectEl.value = ""; return; }
  let exists = false;
  for (let i = 0; i < selectEl.options.length; i++) {
    if (selectEl.options[i].value === val) { exists = true; break; }
  }
  if (!exists) {
    const opt = document.createElement("option");
    opt.value = val;
    opt.textContent = val;
    selectEl.appendChild(opt);
  }
  selectEl.value = val;
}

// 某个值是否已经是下拉里的常规候选项（内置具名或已登记）
function selectHasValue(selectEl, val) {
  if (!selectEl || !val) return false;
  for (let i = 0; i < selectEl.options.length; i++) {
    if (selectEl.options[i].value === val) return true;
  }
  return false;
}

function asStr(v) {
  if (typeof v === "string") return v;
  if (v === null || v === undefined) return "";
  return String(v);
}

function asPlainDict(v) {
  return (v && typeof v === "object" && !Array.isArray(v)) ? v : {};
}

function clonePlain(v) {
  try {
    return JSON.parse(JSON.stringify(v === undefined || v === null ? {} : v));
  } catch (err) {
    return {};
  }
}

// 「值,显示文本」数组 → <option>
function fillSelect(selectEl, options, value) {
  if (!selectEl) return;
  selectEl.innerHTML = "";
  options.forEach(function (pair) {
    const opt = document.createElement("option");
    opt.value = pair[0];
    opt.textContent = pair[1];
    selectEl.appendChild(opt);
  });
  setSelectValue(selectEl, value);
}

// ---------------------------------------------------------------- 节点侧数据规整

function cleanFreeNumber(value) {
  if (typeof value === "boolean" || value === null || value === undefined) return null;
  if (typeof value === "number") return isFinite(value) ? value : null;
  if (typeof value === "string") {
    const text = value.trim();
    if (!text) return null;
    const num = Number(text);
    return isFinite(num) ? num : null;
  }
  return null;
}

function cleanDetectionRef(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  let index = null;
  if (typeof raw.index === "number" && isFinite(raw.index) && raw.index >= 0 && Math.floor(raw.index) === raw.index) {
    index = raw.index;
  }
  const alias = typeof raw.signal_alias === "string" ? raw.signal_alias.trim() : "";
  if (index === null && !alias) return null;
  return { index: index, signal_alias: alias };
}

// 与 ensureFlow 同一类：重建执行器时必须把 motion 带上，否则面板一刷新就丢。
// 什么都没填则返回 null，调用方不写这个键。旧伺服因此保持空运行方式。
// confirm_detection / stop_detection 界面不再填，但旧文件里有的话要原样带回去。
function normalizeMotion(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const mode = raw.mode === "position" || raw.mode === "velocity" ? raw.mode : "";
  const target = cleanFreeNumber(raw.target);
  const speed = cleanFreeNumber(raw.speed);
  // 速度来源："" = 固定值（默认，旧数据兼容）；"register" = 运行时由寄存器/上位设定，
  // speed_register 记寄存器地址或用途说明（也可以留空，由写程序的 agent 安排）。
  const speedSource = raw.speed_source === "register" ? "register" : "";
  let speedRegister = "";
  if (typeof raw.speed_register === "string") speedRegister = raw.speed_register.trim();
  let unit = "";
  if (typeof raw.unit === "string") unit = raw.unit.trim();
  else if (mode === "position" || target !== null) unit = "mm";
  const positionRef = raw.position_ref === "absolute" || raw.position_ref === "relative" ? raw.position_ref : null;
  const confirm = cleanDetectionRef(raw.confirm_detection);
  const stop = cleanDetectionRef(raw.stop_detection);
  if (!mode && target === null && speed === null && !speedSource && !speedRegister
      && !positionRef && !confirm && !stop && (unit === "" || unit === "mm")) {
    return null;
  }
  return {
    mode: mode,
    target: target,
    unit: unit,
    position_ref: positionRef,
    speed: speed,
    speed_source: speedSource,
    speed_register: speedRegister,
    confirm_detection: confirm,
    stop_detection: stop
  };
}

function resolveDetectionRef(detections, ref) {
  const cleaned = cleanDetectionRef(ref);
  if (!cleaned || !Array.isArray(detections)) return null;
  const alias = cleaned.signal_alias;
  const index = cleaned.index;
  if (alias) {
    const matches = [];
    for (let i = 0; i < detections.length; i++) {
      const item = detections[i];
      const name = item && typeof item.signal_alias === "string" ? item.signal_alias.trim() : "";
      if (name === alias) matches.push(i);
    }
    if (matches.length === 1) return matches[0];
    if (matches.length > 1) return matches.indexOf(index) >= 0 ? index : matches[0];
  }
  if (typeof index === "number" && index >= 0 && index < detections.length && detections[index] && typeof detections[index] === "object") {
    return index;
  }
  return null;
}

function cleanSpec(raw) {
  const r = asPlainDict(raw);
  const out = {};
  const texts = ["controller_model", "power", "voltage", "type_name", "end_a_name", "end_b_name"];
  const choices = {
    actuator_mode: ["comm", "pulse", "discrete"],
    speed_mode: ["multi", "analog", "comm"],
    direction_mode: ["single", "reversible"],
    temp_control: ["meter", "plc"]
  };
  texts.forEach(function (key) {
    const text = asStr(r[key]).trim();
    if (text) out[key] = text;
  });
  Object.keys(choices).forEach(function (key) {
    const text = asStr(r[key]).trim();
    if (choices[key].indexOf(text) >= 0) out[key] = text;
  });
  ["vacuum_detect", "vacuum_break", "break_only", "reversible", "fault_signal", "thermal_relay", "home", "speed_adjust", "temp_reached", "has_brake"].forEach(function (key) {
    if (r[key] === true) out[key] = true;
  });
  if (r.vacuum_break_mode === "break_only") {
    out.break_only = true;
    out.vacuum_break = true;
  } else if (r.vacuum_break_mode === "builtin") {
    out.vacuum_break = true;
    delete out.break_only;
  }
  ["custom_di", "custom_do"].forEach(function (key) {
    if (!Object.prototype.hasOwnProperty.call(r, key)) return;
    const num = Number(r[key]);
    if (isFinite(num) && num >= 0) out[key] = Math.round(num);
  });
  return Object.keys(out).length ? out : null;
}

function cleanFieldBag(raw) {
  const r = asPlainDict(raw);
  const out = {};
  Object.keys(r).forEach(function (key) {
    const name = asStr(key).trim();
    if (!name) return;
    const value = r[key];
    if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") out[name] = value;
  });
  return Object.keys(out).length ? out : null;
}

function normalizeExecutorItem(raw) {
  const r = asPlainDict(raw);
  const item = {
    device_id: asStr(r.device_id),
    type: asStr(r.type),
    model: asStr(r.model),
    device_name: asStr(r.device_name).trim(),
    parameters: asPlainDict(r.parameters),
    control_mode: asStr(r.control_mode)
  };
  // 与 ensureFlow 一样：缺了这个键，面板一刷新就把勾选丢掉。空配置不写键。
  if (Object.prototype.hasOwnProperty.call(r, "io_config") && typeof ExecutorIo !== "undefined") {
    const cfg = ExecutorIo.normalizeIoConfig(r.io_config);
    if (cfg) item.io_config = cfg;
  }
  const motion = normalizeMotion(r.motion);
  if (motion) item.motion = motion;
  const spec = cleanSpec(r.spec);
  if (spec) item.spec = spec;
  const fields = cleanFieldBag(r.fields);
  if (fields) item.fields = fields;
  return item;
}

function detectionDetailKeys(type) {
  if (!type) return [];
  if (asStr(type).indexOf("custom:") === 0) return [];
  return DETECTION_FIELDS_BY_TYPE[type] || ["measured_object"];
}

function detectionDetailText(d) {
  const keys = detectionDetailKeys(d && d.type);
  const parts = [];
  for (let i = 0; i < keys.length; i++) {
    const key = keys[i];
    const val = asStr(d && d[key]).trim();
    if (val) parts.push((DETECTION_DETAIL_LABELS[key] || key) + ":" + val);
  }
  return parts.join(", ");
}

function migrateDetectionRecord(raw) {
  const r = asPlainDict(raw);
  const oldType = asStr(r.type).trim();
  const rule = DETECTION_TYPE_MIGRATION[oldType];
  const details = {};
  for (let i = 0; i < DETECTION_DETAIL_FIELDS.length; i++) {
    const key = DETECTION_DETAIL_FIELDS[i];
    details[key] = asStr(r[key]).trim();
  }
  if (!rule) return { type: oldType, details: details };
  const defaults = rule.defaults || {};
  Object.keys(defaults).forEach(function (key) {
    if (!details[key]) details[key] = defaults[key];
  });
  return { type: rule.type, details: details };
}

function cleanLegacyExecutor(raw) {
  const r = asPlainDict(raw);
  const out = {};
  const params = asPlainDict(r.parameters);
  if (Object.keys(params).length) out.parameters = params;
  if (asStr(r.model).trim()) out.model = asStr(r.model).trim();
  if (asStr(r.control_mode).trim()) out.control_mode = asStr(r.control_mode).trim();
  if (r.io_config && typeof r.io_config === "object" && !Array.isArray(r.io_config) && Object.keys(r.io_config).length) {
    out.io_config = r.io_config;
  }
  if (r.motion && typeof r.motion === "object" && !Array.isArray(r.motion) && Object.keys(r.motion).length) {
    out.motion = r.motion;
  }
  return Object.keys(out).length ? out : null;
}

function detectionFromExecutor(raw) {
  const r = asPlainDict(raw);
  const part = asStr(r.part_model).trim();
  const model = asStr(r.model).trim();
  const det = {
    device_id: asStr(r.device_id),
    type: asStr(r.type).trim(),
    part_model: part || model,
    signal_alias: asStr(r.signal_alias),
    signal_type: asStr(r.signal_type)
  };
  for (let i = 0; i < DETECTION_DETAIL_FIELDS.length; i++) {
    const key = DETECTION_DETAIL_FIELDS[i];
    if (Object.prototype.hasOwnProperty.call(r, key)) det[key] = r[key];
  }
  const legacy = {};
  if (model && part && model !== part) legacy.model = model;
  const params = asPlainDict(r.parameters);
  if (Object.keys(params).length) legacy.parameters = params;
  if (asStr(r.control_mode).trim()) legacy.control_mode = asStr(r.control_mode).trim();
  if (r.io_config && typeof r.io_config === "object" && !Array.isArray(r.io_config) && Object.keys(r.io_config).length) {
    legacy.io_config = r.io_config;
  }
  if (r.motion && typeof r.motion === "object" && !Array.isArray(r.motion) && Object.keys(r.motion).length) {
    legacy.motion = r.motion;
  }
  const prior = cleanLegacyExecutor(r.legacy_executor);
  if (prior) {
    Object.keys(prior).forEach(function (key) {
      if (legacy[key] === undefined) legacy[key] = prior[key];
    });
  }
  if (Object.keys(legacy).length) det.legacy_executor = legacy;
  return det;
}

function splitSensorExecutors(executors) {
  const kept = [];
  const moved = [];
  (Array.isArray(executors) ? executors : []).forEach(function (raw) {
    if (!raw || typeof raw !== "object") return;
    const type = asStr(raw.type).trim();
    if (SENSOR_EXECUTOR_TYPES[type]) moved.push(detectionFromExecutor(raw));
    else kept.push(raw);
  });
  return { kept: kept, moved: moved };
}

function cleanPositiveNumber(value) {
  if (typeof value === "boolean" || value === null || value === undefined) return null;
  const text = typeof value === "number" ? String(value) : asStr(value).trim();
  if (!text) return null;
  const num = Number(text);
  if (!isFinite(num) || num <= 0) return null;
  return num;
}

function cleanPositiveInt(value) {
  const num = cleanPositiveNumber(value);
  if (num === null || Math.round(num) !== num) return null;
  return num;
}

function heaterUnitCountOf(detection) {
  const count = cleanPositiveInt(detection && detection.heater_unit_count);
  return count === null ? 1 : count;
}

function unitPowerWOf(detection) {
  const power = cleanPositiveNumber(detection && detection.unit_power_w);
  return power === null ? 600 : power;
}

function normalizeDetectionItem(raw) {
  const r = asPlainDict(raw);
  const migrated = migrateDetectionRecord(r);
  const keep = {};
  detectionDetailKeys(migrated.type).forEach(function (key) { keep[key] = true; });
  const item = {
    device_id: asStr(r.device_id).trim(),
    type: migrated.type,
    part_model: asStr(r.part_model).trim(),
    signal_alias: asStr(r.signal_alias).trim(),
    signal_type: asStr(r.signal_type).trim()
  };
  for (let i = 0; i < DETECTION_DETAIL_FIELDS.length; i++) {
    const key = DETECTION_DETAIL_FIELDS[i];
    item[key] = keep[key] ? migrated.details[key] : "";
  }
  if (item.type === "温度") {
    const count = cleanPositiveInt(r.heater_unit_count);
    if (count !== null) item.heater_unit_count = count;
    const power = cleanPositiveNumber(r.unit_power_w);
    if (power !== null) item.unit_power_w = power;
  }
  const legacy = cleanLegacyExecutor(r.legacy_executor);
  if (legacy) item.legacy_executor = legacy;
  if (r.cylinder_end === "extend" || r.cylinder_end === "retract") item.cylinder_end = r.cylinder_end;
  const fields = cleanFieldBag(r.fields);
  if (fields) item.fields = fields;
  return item;
}

function normalizeEntryDeviceItem(raw) {
  const item = normalizeDetectionItem(raw);
  delete item.device_id;
  return item;
}

// 旧结构（单个 executor / detection 对象）→ 单元素数组；空对象 → 空数组
function legacyItemToArray(raw, normalizer, hasContent) {
  if (!raw || typeof raw !== "object") return [];
  return hasContent(raw) ? [normalizer(raw)] : [];
}

// 后端节点 → 前端模型（executors/detections 为准，旧字段仅作兜底）
function normalizeNodeItems(n) {
  const src = n || {};
  const rawExecs = Array.isArray(src.executors)
    ? src.executors.filter(function (x) { return x && typeof x === "object"; })
    : legacyItemToArray(src.executor, function (x) { return x; }, function (x) {
        return !!(asStr(x.type) || asStr(x.model) || asStr(x.part_model) || asStr(x.control_mode) || asStr(x.signal_alias) || Object.keys(asPlainDict(x.parameters)).length);
      });
  const rawDets = Array.isArray(src.detections)
    ? src.detections.filter(function (x) { return x && typeof x === "object"; })
    : legacyItemToArray(src.detection, function (x) { return x; }, function (x) {
        return !!(asStr(x.type) || asStr(x.part_model) || asStr(x.signal_alias) || asStr(x.signal_type));
      });
  const split = splitSensorExecutors(rawExecs);
  const execs = split.kept.map(normalizeExecutorItem);
  const dets = rawDets.concat(split.moved).map(normalizeDetectionItem);

  return {
    node_id: (src.node_id !== undefined && src.node_id !== null) ? src.node_id : src.id,
    name: asStr(src.name),
    type: asStr(src.type) || "step",
    function: (typeof src.function === "string" && src.function) ? src.function : "other",
    notes: asStr(src.notes),
    outcomes: Array.isArray(src.outcomes) ? src.outcomes : [],
    flow: (src.flow && typeof src.flow === "object") ? src.flow : null,
    executors: execs,
    detections: dets,
    // 画布坐标（v1.4 的 canvas 子对象）→ 前端扁平 x / y；null = 从未定位过，交给自动排布
    x: coordFromCanvas(src, "x"),
    y: coordFromCanvas(src, "y")
  };
}

// ---------------------------------------------------------------- 显示规则（批次 A 逻辑，判定依据换成数组）

function hasExecData(node) {
  return !!(node && Array.isArray(node.executors) && node.executors.length);
}

function hasDetectData(node) {
  return !!(node && Array.isArray(node.detections) && node.detections.length);
}

function isLinkedNode(node) {
  if (!node || !node.flow) return false;
  const id = node.flow.related_action_id;
  return id !== null && id !== undefined && id !== "";
}

function asksPositionQuestion(node) {
  if (node && node.type === "step" && isLinkedNode(node)) {
    // 本步运行方式是「走速度」→ 没有位置概念，不问「是否同一位置」。
    // （伺服每一步的运行方式各自填；还没填时先按类型问，填成速度后区块会自动收起。）
    const m0 = firstExecOf(node);
    if (m0 && m0.motion && m0.motion.mode === "velocity") return false;
    return !!POSITION_QUESTION_TYPES[followedExecType(node)];
  }
  const list = (node && node.executors) || [];
  for (let i = 0; i < list.length; i++) {
    if (list[i] && POSITION_QUESTION_TYPES[list[i].type]) return true;
  }
  return false;
}

function asksMotionQuestion(node) {
  if (node && node.type === "step" && isLinkedNode(node)) {
    return !!MOTION_TYPES[followedExecType(node)];
  }
  const list = (node && node.executors) || [];
  for (let i = 0; i < list.length; i++) {
    if (list[i] && MOTION_TYPES[list[i].type]) return true;
  }
  return false;
}

function offersStopDirection(node) {
  if (node && isLinkedNode(node)) return !!STOP_DIRECTION_TYPES[followedExecType(node)];
  const list = (node && node.executors) || [];
  for (let i = 0; i < list.length; i++) {
    if (list[i] && STOP_DIRECTION_TYPES[list[i].type]) return true;
  }
  return false;
}

// 下拉里的「停止」「回原点」：伺服和电动推杆才出现。已经存成旧值的仍显示，避免看起来像被清掉。
function refreshDirectionOptions(node, direction) {
  const dirEl = document.getElementById("action-direction");
  if (!dirEl) return false;
  const offer = offersStopDirection(node);
  const showStop = offer || direction === "stop";
  const showHome = offer || direction === "home";
  const cylinder = cylinderForDirection(node);
  const labels = cylinderEndLabels(cylinder);
  const anchor = anchorCylinderEnd(node, labels);
  const sameName = labels[anchor] || CYLINDER_END_DEFAULT.extend;
  const reverseName = labels[anchor === "extend" ? "retract" : "extend"] || CYLINDER_END_DEFAULT.retract;
  for (let i = 0; i < dirEl.options.length; i++) {
    const opt = dirEl.options[i];
    if (opt.value === "stop") opt.hidden = !showStop;
    if (opt.value === "home") opt.hidden = !showHome;
    if (opt.value === "same") opt.textContent = cylinder ? (sameName + "（再次执行）") : "同方向（再次执行）";
    if (opt.value === "reverse") opt.textContent = cylinder ? (reverseName + "（复位/返回）") : "反方向（复位/返回）";
  }
  return offer;
}

function panelContext(node) {
  const flow = (node && node.flow && typeof node.flow === "object") ? node.flow : {};
  const kind = node ? (node.type || "step") : "";
  const direction = (flow.action_direction === "same" || flow.action_direction === "reverse" || flow.action_direction === "stop" || flow.action_direction === "home")
    ? flow.action_direction : "";
  return {
    kind: kind,
    structure: STRUCTURE_NODE_TYPES.indexOf(kind) >= 0,
    decision: kind === "decision",
    step: kind === "step",
    fn: (node && node.function) || "other",
    linked: isLinkedNode(node),
    direction: direction,
    samePosition: flow.same_position === true ? true : (flow.same_position === false ? false : null),
    asksPosition: asksPositionQuestion(node),
    asksMotion: asksMotionQuestion(node),
    hasExec: hasExecData(node),
    hasDetect: hasDetectData(node),
    cylinderLinked: isCylinderLinkedNode(node),
    heaterWait: isHeaterWaitNode(node)
  };
}

// 侧栏每一块：什么时候显示。preserve=true 表示藏起来时不动节点上的数据。
// 伺服点表「藏了就清勾」不在这张表里，那是勾选的例外；动作方向、是否同一位置不要照做。
// 以后加一块或一种显隐，在这里加一行，不要另写一套 if。
const PANEL_SECTION_RULES = [
  { id: "related", preserve: true, show: function (ctx) { return !ctx.structure; } },
  { id: "direction", preserve: true, show: function (ctx) {
      // 检测复用（关联到检测步、引用同一个开关）没有动作方向可言 —— 不问正/反/回原
      if (ctx.linked && ctx.step && ctx.fn === "status_feedback") return false;
      return ctx.linked && ctx.step;
    } },
  { id: "samePosition", preserve: true, show: function (ctx) {
      return ctx.linked && ctx.step && ctx.direction === "same" && ctx.asksPosition;
    } },
  { id: "function", preserve: true, show: function (ctx) {
      if (ctx.structure || (ctx.linked && ctx.step)) return false;
      return true;
    } },
  { id: "exec", preserve: true, show: function (ctx) {
      if (ctx.structure || (ctx.linked && ctx.step)) return false;
      const rule = FUNCTION_SECTION_RULES[ctx.fn] || FUNCTION_SECTION_RULES.other;
      return !!(rule.exec || ctx.hasExec);
    } },
  { id: "detect", preserve: true, show: function (ctx) {
      if (ctx.structure) return false;
      if (ctx.heaterWait || ctx.cylinderLinked) return false;
      // 检测复用：关联到检测步（引用同一个开关）→ 收起检测卡片，显示引用行
      if (ctx.linked && ctx.step && ctx.fn === "status_feedback") return false;
      if (ctx.linked && ctx.step) {
        if (ctx.direction === "stop" || ctx.direction === "home") return false;
        if (ctx.direction === "reverse") return true;
        if (ctx.direction === "same" && !ctx.asksPosition) return false;
        if (ctx.direction === "same" && ctx.asksPosition) return ctx.samePosition !== true;
      }
      const rule = FUNCTION_SECTION_RULES[ctx.fn] || FUNCTION_SECTION_RULES.other;
      return !!(rule.detect || ctx.hasDetect);
    } },
  { id: "fail", preserve: true, show: function (ctx) { return !ctx.structure; } },
  { id: "timeout", preserve: true, show: function (ctx) { return !ctx.structure; } },
  // 本步时长只问普通步骤。判断是在等条件成不成立，不问「要做多久」。藏起来不删已填的数。
  { id: "duration", preserve: true, show: function (ctx) { return ctx.step; } },
  { id: "retry", preserve: true, show: function (ctx) { return ctx.decision; } },
  { id: "alarm", preserve: true, show: function (ctx) { return !ctx.structure; } },
  { id: "structLinkedLine", preserve: true, show: function (ctx) { return ctx.linked && ctx.structure; } },
  // 伺服运行方式。关联步骤会收起执行机构卡片，这一块仍要能填（每一步的位置/速度不一样）。
  // 方向是停止或回原点时不用再填 —— 回原由程序按固定方式完成。收起时不删 executors[].motion。
  { id: "motion", preserve: true, show: function (ctx) {
      return !ctx.structure && ctx.asksMotion && ctx.direction !== "stop" && ctx.direction !== "home";
    } },
  // 结束块没有下一步，不再放「连接节点」。
  { id: "connect", preserve: true, show: function (ctx) { return ctx.kind !== "end"; } }
];

function panelSectionById(id) {
  for (let i = 0; i < PANEL_SECTION_RULES.length; i++) {
    if (PANEL_SECTION_RULES[i].id === id) return PANEL_SECTION_RULES[i];
  }
  return null;
}

function sectionVisible(id, node) {
  const row = panelSectionById(id);
  if (!row || !node) return false;
  return !!row.show(panelContext(node));
}

// 藏起来时用内存里的抄件。live 为假时不许采用 fromDom（空卡片会把 executors / detections 读成 []）。
function keepHiddenList(live, fromDom, memory) {
  if (!live) return Array.isArray(memory) ? memory.slice() : [];
  return fromDom;
}

function sectionRuleFor(node) {
  const fnRule = FUNCTION_SECTION_RULES[(node && node.function) || "other"] || FUNCTION_SECTION_RULES.other;
  const structure = !!(node && STRUCTURE_NODE_TYPES.indexOf(node.type) >= 0);
  if (!node) {
    return {
      fn: false, exec: false, det: false, simple: false, structure: false,
      related: false, direction: false, samePosition: false,
      fail: false, timeout: false, duration: false, retry: false, alarm: false, structLinkedLine: false,
      motion: false, connect: false
    };
  }
  return {
    fn: sectionVisible("function", node),
    exec: sectionVisible("exec", node),
    det: sectionVisible("detect", node),
    simple: !!fnRule.simple && !(isLinkedNode(node) && node.type === "step"),
    structure: structure,
    leftover: structure && (hasExecData(node) || hasDetectData(node)),
    related: sectionVisible("related", node),
    direction: sectionVisible("direction", node),
    samePosition: sectionVisible("samePosition", node),
    fail: sectionVisible("fail", node),
    timeout: sectionVisible("timeout", node),
    duration: sectionVisible("duration", node),
    retry: sectionVisible("retry", node),
    alarm: sectionVisible("alarm", node),
    structLinkedLine: sectionVisible("structLinkedLine", node),
    motion: sectionVisible("motion", node),
    connect: sectionVisible("connect", node)
  };
}

// DO/DI 标识：让用户一眼看出这步是产生输出还是消耗输入
function refreshIoBadge(node) {
  const badge = el("func-io-badge");
  if (!badge) return;
  showEl(badge, true);   // 它在 HTML 里初始是 display:none，得显式打开
  const io = node ? FUNCTION_IO[node.function] : null;
  if (!io) {
    badge.textContent = "未指定信号方向（other）";
    badge.className = "io-badge io-badge-none";
    return;
  }
  badge.textContent = io.text + " · " + io.dir;
  // 四档：DO（橙） / DI（蓝） / 通讯（紫） / 提示（灰绿，v1.6 报警提示）
  const badgeCls = io.dir === "DO" ? "io-badge-do"
                 : io.dir === "通讯" ? "io-badge-com"
                 : io.dir === "提示" ? "io-badge-hint"
                 : "io-badge-di";
  badge.className = "io-badge " + badgeCls;
}

// 选中节点时按「节点类型 + 信号角色」决定展开哪些录入区，无选中时全部收起
function refreshSignalSections() {
  const fnSection = el("function-section");
  const execSection = el("executor-section");
  const detSection = el("detection-section");
  const hintEl = el("node-role-hint");
  const relSection = el("related-action-section");   // T014 重构：关联动作（第 1 层入口）
  const n = findNode(selectedNodeId);

  if (!n) {
    showEl(fnSection, false);
    showEl(execSection, false);
    showEl(detSection, false);
    showEl(hintEl, false);
    showEl(relSection, false);
    showEl(el("linked-wait-line"), false);
    cardPanelNodeId = null;
    cardPanelToken = -1;
    refreshMotionSection();
    return;
  }

  const rule = sectionRuleFor(n);
  if (hintEl && rule.structure) {
    let text = n.type === "branch"
      ? "分支：上一步做完后，从这里拉出去的每一条线同时开始。"
      : n.type === "merge"
        ? "汇合：所有进来的路都做完，才继续往下走。"
        : "结束：流程走到这里停住。";
    if (rule.leftover) {
      text += " 这块上还留着以前填的器件。要清掉的话，先把类型改回「步骤」，在对应地方清空，再改回来。";
    }
    if (rule.structLinkedLine && n.flow) {
      text += " 仍与 " + flowTargetLabel(n.flow.related_action_id) + " 为同一台。";
    }
    hintEl.textContent = text;
  }
  showEl(hintEl, rule.structure);
  showEl(relSection, rule.related);
  showEl(el("action-direction-section"), rule.direction);
  showEl(el("same-position-section"), rule.samePosition);
  showEl(fnSection, rule.fn);
  showEl(execSection, rule.exec);
  showEl(detSection, rule.det);
  const waitEl = el("linked-wait-line");
  if (waitEl) {
    const waitText = linkedWaitText(n);
    waitEl.textContent = waitText;
    showEl(waitEl, !!waitText);
  }
  showEl(el("connection-section"), rule.connect);
  // 安全保护这类角色只需要器件与信号类型，不需要信号别名
  if (detSection) detSection.classList.toggle("hide-alias", !!rule.simple);

  const funcEl = el("prop-function");
  if (funcEl) setSelectValue(funcEl, n.function || "other");
  refreshIoBadge(n);
  refreshRelatedActionSection();
  refreshDirectionFields(n);
  refreshAlarmSection(n);

  // 只在「切换了节点」或「器件库变了」时重建卡片列表，
  // 常见的 render()（改名 / 拖动 / 保存）不重建，免得打断正在输入的那张卡
  if (cardPanelNodeId !== n.node_id || cardPanelToken !== deviceToken || cardPanelTypeToken !== typeLibraryToken) {
    renderDeviceCards("exec");
    renderDeviceCards("detect");
    cardPanelNodeId = n.node_id;
    cardPanelToken = deviceToken;
    cardPanelTypeToken = typeLibraryToken;
  }
  refreshMotionSection();
}

// ---------------------------------------------------------------- 卡片构建小工具

function fieldWrap(labelText, role) {
  const wrap = document.createElement("div");
  wrap.className = "dev-field";
  if (role) wrap.setAttribute("data-role", role);
  const lb = document.createElement("label");
  lb.textContent = labelText;
  wrap.appendChild(lb);
  return wrap;
}

function textField(labelText, field, value, placeholder, role) {
  const wrap = fieldWrap(labelText, role);
  const inp = document.createElement("input");
  inp.type = "text";
  inp.setAttribute("data-field", field);
  inp.placeholder = placeholder || "";
  inp.value = value || "";
  wrap.appendChild(inp);
  return wrap;
}

function selectField(labelText, field, options, value, role) {
  const wrap = fieldWrap(labelText, role);
  const sel = document.createElement("select");
  sel.setAttribute("data-field", field);
  fillSelect(sel, options, value);
  wrap.appendChild(sel);
  return wrap;
}

// 类型下拉 + 「＋」登记按钮；登记过的名称会插到「其他（自定义）」之前
function typeField(kind, options, rawType, storeKey) {
  const wrap = fieldWrap("类型", "type");
  const row = document.createElement("div");
  row.className = "type-row";

  const sel = document.createElement("select");
  sel.setAttribute("data-field", "type");
  fillSelect(sel, options, "");
  applyStoredTypes(sel, storeKey);
  // 认不出的类型（含已登记的自定义类型）→ 已登记的直接选中，没登记过的走「其他（自定义）」
  const useCustom = !!rawType && !selectHasValue(sel, rawType);
  setSelectValue(sel, useCustom ? CUSTOM_TYPE_VALUE : rawType);

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn-register-type";
  btn.setAttribute("data-register", kind);
  btn.title = "把「自定义类型」框里的名称登记为常驻候选";
  btn.textContent = "＋";

  row.appendChild(sel);
  row.appendChild(btn);
  wrap.appendChild(row);
  return wrap;
}

// 自定义类型的自由文本框：初始只在需要时显示
function customTypeField(kind, rawType, show) {
  const wrap = fieldWrap("自定义类型", "custom");
  const inp = document.createElement("input");
  inp.type = "text";
  inp.setAttribute("data-field", "type_custom");
  inp.placeholder = kind === "exec" ? "输入器件类型名称" : "输入检测类型名称";
  inp.value = rawType || "";
  wrap.appendChild(inp);
  wrap.style.display = show ? "block" : "none";
  return wrap;
}

function cardHead(title, index, kind) {
  const head = document.createElement("div");
  head.className = "dev-card-head";
  const sp = document.createElement("span");
  sp.className = "dev-card-title";
  sp.textContent = title + " " + (index + 1);
  const del = document.createElement("button");
  del.type = "button";
  del.className = "dev-card-del";
  del.textContent = "删除";
  del.setAttribute("data-del-kind", kind);
  del.setAttribute("data-del-index", String(index));
  head.appendChild(sp);
  head.appendChild(del);
  return head;
}

function deviceRefField(currentId) {
  const wrap = fieldWrap("引用器件");
  const sel = document.createElement("select");
  sel.setAttribute("data-field", "device_id");
  const opts = [["", "（不使用器件库 · 直接填）"]];
  devices.forEach(function (d) {
    if (d.category === "system") return;   // 系统设备不参与流程步骤
    opts.push([d.device_id, d.device_id + " " + (d.name || "(未命名)") + (d.model ? " · " + d.model : "")]);
  });
  if (currentId && !deviceById(currentId)) {
    opts.push([currentId, currentId + "（已失效）"]);
  }
  fillSelect(sel, opts, currentId || "");
  wrap.appendChild(sel);
  return wrap;
}

function summaryLine(text) {
  const div = document.createElement("div");
  div.className = "dev-summary";
  div.textContent = text;
  return div;
}

function deviceSummaryText(dev) {
  const parts = [dev.name || dev.device_id, executorTypeText(dev.type) || dev.type];
  if (dev.model) parts.push(dev.model);
  const ps = paramSpecs(dev.parameters);
  if (ps) parts.push(ps);
  if (dev.control_mode) parts.push(dev.control_mode);
  if (dev.signal_alias) parts.push("别名 " + dev.signal_alias);
  if (dev.signal_type) parts.push(dev.signal_type);
  return parts.filter(Boolean).join(" · ");
}

// ---------------------------------------------------------------- 执行机构卡片

// 按类型重建参数区：已知类型 → 预定义输入行；未知/自定义 → 自由键值对行
function buildParamsUI(container, label, currentParams, type) {
  if (!container) return;
  container.innerHTML = "";
  const params = asPlainDict(currentParams);
  const fields = EXECUTOR_PARAM_FIELDS[type];
  showEl(label, true);

  if (fields) {
    fields.forEach(function (key) {
      const row = document.createElement("div");
      row.className = "exec-param-row";
      const lbl = document.createElement("label");
      lbl.textContent = PARAM_KEY_LABELS[key] || key;
      const inp = document.createElement("input");
      inp.type = "number";
      inp.step = "any";
      inp.placeholder = key;
      inp.value = (params[key] === undefined || params[key] === null) ? "" : params[key];
      inp.setAttribute("data-param-key", key);
      row.appendChild(lbl);
      row.appendChild(inp);
      container.appendChild(row);
    });
  } else {
    const keys = Object.keys(params);
    if (keys.length) {
      keys.forEach(function (k) { container.appendChild(makeFreeParamRow("参数", k, params[k])); });
    } else {
      container.appendChild(makeFreeParamRow("参数", "", ""));
    }
  }

  const addBtn = document.createElement("button");
  addBtn.type = "button";
  addBtn.className = "btn-add-param";
  addBtn.textContent = "+ 添加参数";
  addBtn.addEventListener("click", function () {
    container.insertBefore(makeFreeParamRow("自定义", "", ""), addBtn);
  });
  container.appendChild(addBtn);
}

// 自由键值对行（自定义类型的参数、或「+ 添加参数」新增的行）
function makeFreeParamRow(labelText, key, val) {
  const row = document.createElement("div");
  row.className = "exec-param-row";
  if (labelText) {
    const lbl = document.createElement("label");
    lbl.textContent = labelText;
    row.appendChild(lbl);
  }
  const keyInp = document.createElement("input");
  keyInp.type = "text";
  keyInp.className = "custom-param-key";
  keyInp.placeholder = "参数名";
  if (key) keyInp.value = key;
  const valInp = document.createElement("input");
  valInp.type = "text";
  valInp.className = "custom-param-val";
  valInp.placeholder = "值";
  if (val !== undefined && val !== null) valInp.value = val;
  row.appendChild(keyInp);
  row.appendChild(valInp);
  return row;
}

// 参数区 → parameters 对象：纯数字串收敛为 number，"20mm" 这类原样保留字符串
function collectParams(container, prior) {
  if (!container || container.style.display === "none") return clonePlain(asPlainDict(prior));
  const result = {};
  if (!container) return result;

  container.querySelectorAll("input[data-param-key]").forEach(function (inp) {
    const raw = inp.value;
    if (raw === "" || raw === null || raw === undefined) return;
    const num = parseFloat(raw);
    result[inp.getAttribute("data-param-key")] = (isNaN(num) || String(num) !== String(raw)) ? raw : num;
  });

  container.querySelectorAll("input.custom-param-key").forEach(function (keyInp) {
    const key = (keyInp.value || "").trim();
    if (!key) return;
    const row = keyInp.parentElement;
    const valInp = row ? row.querySelector("input.custom-param-val") : null;
    const val = valInp ? (valInp.value || "").trim() : "";
    if (val === "") return;
    const num = parseFloat(val);
    result[key] = (isNaN(num) || String(num) !== val) ? val : num;
  });

  return result;
}

// 切类型时参数跟着类型走：已知类型保留本类型字段，自定义/未知类型从零开始
function paramsForType(params, type) {
  const fields = EXECUTOR_PARAM_FIELDS[type];
  if (!fields) return {};
  const kept = {};
  fields.forEach(function (k) {
    if (params && params[k] !== undefined) kept[k] = params[k];
  });
  return kept;
}

function cardExecType(card, fallback) {
  const sel = card ? card.querySelector('[data-field="type"]') : null;
  if (!sel) return fallback || "";
  return currentExecTypeOfCard(card, fallback);
}

function syncExecModeRow(card) {
  const sel = card ? card.querySelector('[data-field="control_mode"]') : null;
  if (!sel) return;
  const wrap = sel.closest(".dev-field") || sel.parentElement;
  if (!wrap) return;
  const type = cardExecType(card, "");
  wrap.style.display = (type === "servo" || type === "electric_actuator") ? "none" : "";
}

function ioCheck(key, label, when, checked) {
  const lab = document.createElement("label");
  lab.className = "exec-io-choice";
  lab.setAttribute("data-io-when", when);
  const inp = document.createElement("input");
  inp.type = "checkbox";
  inp.setAttribute("data-field", "io_" + key);
  inp.checked = checked === true;
  lab.appendChild(inp);
  lab.appendChild(document.createTextNode(label));
  return lab;
}

function applyIoVisibility(box, bus) {
  if (!box) return;
  box.querySelectorAll("[data-io-when]").forEach(function (el) {
    const when = el.getAttribute("data-io-when") || "";
    if (when === "always") {
      el.style.display = "flex";
      return;
    }
    const ok = !!bus && when.split(" ").indexOf(bus) >= 0;
    el.style.display = ok ? "flex" : "none";
  });
}

function clearHiddenIoChecks(box) {
  if (!box) return;
  box.querySelectorAll('input[type="checkbox"]').forEach(function (inp) {
    const lab = inp.closest("[data-io-when]");
    if (lab && lab.style.display === "none") inp.checked = false;
  });
}

function readIoConfigFromBox(box, type, priorCfg) {
  const prior = priorCfg || {};
  const cfg = ExecutorIo.blankIoConfig();
  function on(key) {
    const inp = box.querySelector('[data-field="io_' + key + '"]');
    if (!inp) return prior[key] === true;
    const lab = inp.closest("[data-io-when]");
    if (lab && lab.style.display === "none") return prior[key] === true;
    return !!inp.checked;
  }
  if (type === "electric_actuator") {
    cfg.hs_di_1 = on("hs_di_1");
    cfg.hs_di_2 = on("hs_di_2");
    cfg.do_extend = on("do_extend");
    cfg.do_retract = on("do_retract");
    cfg.di_home = on("di_home");
    cfg.do_pulse = on("do_pulse");
    cfg.do_direction = on("do_direction");
    return cfg;
  }
  const picked = box.querySelector('input[data-field="control_bus"]:checked');
  cfg.control_bus = picked ? picked.value : (prior.control_bus || "");
  ["di_home", "di_limit_pos", "di_limit_neg", "di_alarm", "do_pulse", "do_direction", "do_alarm_reset"].forEach(function (key) {
    cfg[key] = on(key);
  });
  return cfg;
}

function collectIoConfig(card, prior, type) {
  const box = card ? card.querySelector("[data-io]") : null;
  const touched = !!(box && box.getAttribute("data-io-touched") === "1");
  if (type !== "servo" && type !== "electric_actuator") {
    return ExecutorIo.normalizeIoConfig(prior && prior.io_config);
  }
  if (!touched) return ExecutorIo.normalizeIoConfig(prior && prior.io_config);
  if (!box || box.style.display === "none") return ExecutorIo.normalizeIoConfig(prior && prior.io_config);
  return ExecutorIo.normalizeIoConfig(readIoConfigFromBox(box, type, prior && prior.io_config));
}

function attachIo(card, prior, item) {
  const cfg = collectIoConfig(card, prior, item.type);
  if (cfg) item.io_config = cfg;
  else delete item.io_config;
  if (!item.device_id && item.type === "servo" && cfg && (cfg.control_bus === "bus" || cfg.control_bus === "pulse")) {
    item.control_mode = cfg.control_bus === "pulse" ? "脉冲控制" : "总线";
  }
  return item;
}

function previewIoExecutor(card, prior) {
  const type = cardExecType(card, prior && prior.type);
  const exec = {
    type: type,
    control_mode: (prior && prior.control_mode) || cardFieldValue(card, "control_mode") || "",
    spec: collectSpec(card, prior) || (prior && prior.spec) || {}
  };
  const box = card.querySelector("[data-io]");
  const touched = !!(box && box.getAttribute("data-io-touched") === "1");
  if (touched && box) {
    const cfg = ExecutorIo.normalizeIoConfig(readIoConfigFromBox(box, type, prior && prior.io_config));
    if (cfg) {
      exec.io_config = cfg;
      if (type === "servo" && cfg.control_bus === "pulse") exec.control_mode = "脉冲控制";
      if (type === "servo" && cfg.control_bus === "bus") exec.control_mode = "总线";
    }
  } else if (prior && prior.io_config) {
    exec.io_config = prior.io_config;
  }
  return exec;
}

function refreshIoSum(card) {
  const sum = card ? card.querySelector("[data-io-sum]") : null;
  if (!sum) return;
  const n = findNode(selectedNodeId);
  const idx = Number(card.getAttribute("data-index"));
  const prior = n && Array.isArray(n.executors) ? n.executors[idx] : null;
  sum.textContent = ExecutorIo.formatIoTally(previewIoExecutor(card, prior));
}

function fillIoBox(box, card, item) {
  const type = cardExecType(card, item && item.type);
  const index = card && card.getAttribute("data-index") ? card.getAttribute("data-index") : "0";
  box.innerHTML = "";
  box.setAttribute("data-io-touched", "0");
  if (type !== "servo" && type !== "electric_actuator") {
    box.style.display = "none";
    return;
  }
  box.style.display = "block";
  const cfg = (item && item.io_config) || {};
  const explicit = cfg.control_bus === "bus" || cfg.control_bus === "pulse";
  let shown = explicit ? cfg.control_bus : "";
  if (!shown && type === "servo") {
    const mode = (item && item.control_mode) || "";
    if (mode.indexOf("脉冲") >= 0) shown = "pulse";
    else if (mode.indexOf("总线") >= 0) shown = "bus";
  }

  const title = document.createElement("div");
  title.className = "exec-io-title";
  title.textContent = type === "servo" ? "伺服控制方式" : "电动推杆（高速输入）";
  box.appendChild(title);

  const hint = document.createElement("p");
  hint.className = "exec-io-hint";
  hint.textContent = type === "servo"
    ? "先选总线或脉冲，再勾这一台要占的点。"
    : "霍尔用来数行程，最多两路高速输入。伸出、缩回各占一个输出。";
  box.appendChild(hint);

  if (type === "servo") {
    [["bus", "总线"], ["pulse", "脉冲"]].forEach(function (pair) {
      const lab = document.createElement("label");
      lab.className = "exec-io-choice";
      const inp = document.createElement("input");
      inp.type = "radio";
      inp.name = "exec-io-bus-" + index;
      inp.value = pair[0];
      inp.setAttribute("data-field", "control_bus");
      inp.checked = shown === pair[0];
      lab.appendChild(inp);
      lab.appendChild(document.createTextNode(pair[1]));
      box.appendChild(lab);
    });
    box.appendChild(ioCheck("di_home", "原点信号", "bus pulse", cfg.di_home));
    box.appendChild(ioCheck("di_limit_pos", "正向到头", "bus pulse", cfg.di_limit_pos));
    box.appendChild(ioCheck("di_limit_neg", "反向到头", "bus pulse", cfg.di_limit_neg));
    box.appendChild(ioCheck("do_pulse", "发脉冲（高速输出）", "pulse", cfg.do_pulse));
    box.appendChild(ioCheck("do_direction", "方向", "pulse", cfg.do_direction));
    box.appendChild(ioCheck("di_alarm", "伺服报警", "pulse", cfg.di_alarm));
    box.appendChild(ioCheck("do_alarm_reset", "清报警", "pulse", cfg.do_alarm_reset));
    applyIoVisibility(box, shown);
  } else {
    const spec = (item && item.spec) || {};
    const mode = spec.actuator_mode === "comm" || spec.actuator_mode === "pulse" || spec.actuator_mode === "discrete"
      ? spec.actuator_mode : "legacy";
    box.appendChild(ioCheck("hs_di_1", "霍尔计数 1（高速输入）", "discrete legacy", cfg.hs_di_1));
    box.appendChild(ioCheck("hs_di_2", "霍尔计数 2（高速输入）", "discrete legacy", cfg.hs_di_2));
    box.appendChild(ioCheck("do_extend", "伸出", "discrete legacy", cfg.do_extend));
    box.appendChild(ioCheck("do_retract", "缩回", "discrete legacy", cfg.do_retract));
    box.appendChild(ioCheck("do_pulse", "发脉冲（高速输出）", "pulse", cfg.do_pulse));
    box.appendChild(ioCheck("do_direction", "方向", "pulse", cfg.do_direction));
    box.appendChild(ioCheck("di_home", "原点", "pulse", cfg.di_home));
    applyIoVisibility(box, mode);
  }

  const sum = document.createElement("p");
  sum.className = "exec-io-sum";
  sum.setAttribute("data-io-sum", "1");
  box.appendChild(sum);
  refreshIoSum(card);
}

let motionPanelKey = "";
let motionRendering = false;

function motionCardKey(n) {
  const parts = [String(n.node_id)];
  (n.executors || []).forEach(function (ex, i) {
    if (ex && MOTION_TYPES[ex.type]) parts.push(String(i));
  });
  return parts.join(",");
}

function commitServoMotion(node, index, motion) {
  if (!node || !sectionVisible("motion", node)) return;
  if (!Array.isArray(node.executors) || !node.executors[index]) return;
  const cleaned = normalizeMotion(motion);
  if (cleaned) node.executors[index].motion = cleaned;
  else delete node.executors[index].motion;
  syncNodeAll(node.node_id);
}

function applyMotionModeVisibility(card, mode) {
  if (!card) return;
  const pos = card.querySelector("[data-motion-position]");
  const vel = card.querySelector("[data-motion-velocity]");
  if (pos) pos.style.display = mode === "position" ? "block" : "none";
  if (vel) vel.style.display = mode === "velocity" ? "block" : "none";
}

function setMotionControl(card, field, value) {
  const input = card.querySelector('[data-motion-field="' + field + '"]');
  if (!input || document.activeElement === input) return;
  if (input.value !== value) input.value = value;
}

function motionNumberField(labelText, field, index, placeholder) {
  const wrap = fieldWrap(labelText);
  const inp = document.createElement("input");
  inp.type = "number";
  inp.step = "any";
  inp.setAttribute("data-motion-field", field);
  inp.setAttribute("data-motion-index", String(index));
  inp.placeholder = placeholder || "";
  wrap.appendChild(inp);
  return wrap;
}

function motionTextField(labelText, field, index, placeholder) {
  const wrap = fieldWrap(labelText);
  const inp = document.createElement("input");
  inp.type = "text";
  inp.setAttribute("data-motion-field", field);
  inp.setAttribute("data-motion-index", String(index));
  inp.placeholder = placeholder || "";
  wrap.appendChild(inp);
  return wrap;
}

function motionSelect(field, index, options) {
  const sel = document.createElement("select");
  sel.setAttribute("data-motion-field", field);
  sel.setAttribute("data-motion-index", String(index));
  fillSelect(sel, options, "");
  return sel;
}

function buildMotionCard(n, index) {
  const card = document.createElement("div");
  card.className = "exec-io-box";
  card.setAttribute("data-motion-card", "1");
  card.setAttribute("data-motion-index", String(index));
  const servoCount = (n.executors || []).filter(function (ex) { return ex && ex.type === "servo"; }).length;
  if (servoCount > 1) {
    const title = document.createElement("div");
    title.className = "exec-io-title";
    title.textContent = "动作 " + (index + 1);
    card.appendChild(title);
  }

  const modeWrap = fieldWrap("运行方式");
  modeWrap.appendChild(motionSelect("mode", index, [
    ["", "请选择"],
    ["position", "走位置"],
    ["velocity", "走速度"]
  ]));
  card.appendChild(modeWrap);

  const pos = document.createElement("div");
  pos.setAttribute("data-motion-position", "1");
  pos.appendChild(motionNumberField("目标位置", "target", index, "填数字，正负都可以"));
  pos.appendChild(motionTextField("单位", "unit", index, "mm"));
  const refWrap = fieldWrap("绝对 / 相对");
  refWrap.appendChild(motionSelect("position_ref", index, [
    ["", "请选择"],
    ["absolute", "绝对位置"],
    ["relative", "相对位置"]
  ]));
  pos.appendChild(refWrap);
  const posHint = document.createElement("p");
  posHint.className = "exec-io-hint";
  posHint.textContent = "伺服自己报到位，这一步就成功。还要一个检测开关一起确认的话，另画一步检测，再用汇合等两边都到。";
  pos.appendChild(posHint);
  card.appendChild(pos);

  const vel = document.createElement("div");
  vel.setAttribute("data-motion-velocity", "1");
  vel.appendChild(motionNumberField("速度", "speed", index, "填数字，单位以后再定"));
  const srcWrap = fieldWrap("速度来源");
  srcWrap.appendChild(motionSelect("speed_source", index, [
    ["", "固定值（写死在程序里）"],
    ["register", "由寄存器设定（运行时可改）"]
  ]));
  vel.appendChild(srcWrap);
  const reg = motionTextField("寄存器 / 说明", "speed_register", index, "如 D200；地址没定就写用途，如 触摸屏速度设定");
  reg.setAttribute("data-motion-register", "1");
  reg.style.display = "none";
  vel.appendChild(reg);
  const velHint = document.createElement("p");
  velHint.className = "exec-io-hint";
  velHint.textContent = "伺服按这个速度转起来，这一步就成功。它会一直转，直到后面有一步关联到这台，方向选「停止」。"
    + "速度要运行时才定（触摸屏/上位机改）→ 来源选「由寄存器设定」，写程序的 agent 会据此安排一个寄存器，不会把速度写死。";
  vel.appendChild(velHint);
  card.appendChild(vel);
  return card;
}

function refreshMotionCards(n) {
  const list = el("motion-list");
  if (!list || !n) return;
  list.querySelectorAll("[data-motion-card]").forEach(function (card) {
    const index = Number(card.getAttribute("data-motion-index"));
    const ex = (n.executors || [])[index] || {};
    const motion = normalizeMotion(ex.motion) || {
      mode: "", target: null, unit: "", position_ref: null, speed: null,
      confirm_detection: null, stop_detection: null
    };
    setMotionControl(card, "mode", motion.mode || "");
    setMotionControl(card, "target", motion.target === null || motion.target === undefined ? "" : String(motion.target));
    setMotionControl(card, "unit", motion.unit || "");
    setMotionControl(card, "position_ref", motion.position_ref || "");
    setMotionControl(card, "speed", motion.speed === null || motion.speed === undefined ? "" : String(motion.speed));
    setMotionControl(card, "speed_source", motion.speed_source || "");
    setMotionControl(card, "speed_register", motion.speed_register || "");
    applyMotionModeVisibility(card, motion.mode);
    applyMotionRegisterVisibility(card, motion.speed_source || "");
  });
}

function refreshMotionSection() {
  const section = el("motion-section");
  if (!section) return;
  const n = findNode(selectedNodeId);
  const show = !!(n && sectionVisible("motion", n));
  showEl(section, show);
  if (!show || !n) {
    motionPanelKey = "";
    return;
  }
  const hint = el("motion-role-hint");
  if (hint) {
    const wrong = (n.function || "other") !== "actuator_output";
    hint.textContent = "这一步有伺服，但信号角色不是「执行动作」。建议改成「执行动作」，后面写程序才按输出去做。不改也可以，已经填的运行方式会留着。";
    showEl(hint, wrong);
  }
  const list = el("motion-list");
  if (!list) return;
  const key = motionCardKey(n);
  if (motionPanelKey !== key) {
    motionRendering = true;
    try {
      list.innerHTML = "";
      (n.executors || []).forEach(function (ex, i) {
        if (ex && ex.type === "servo") list.appendChild(buildMotionCard(n, i));
      });
      motionPanelKey = key;
    } finally {
      motionRendering = false;
    }
  }
  refreshMotionCards(n);
}

function onMotionField(evt) {
  if (motionRendering) return;
  const target = evt.target;
  if (!target || !target.getAttribute || target.isConnected === false) return;
  const field = target.getAttribute("data-motion-field");
  if (!field) return;
  const n = findNode(selectedNodeId);
  if (!n || !sectionVisible("motion", n)) return;
  const index = Number(target.getAttribute("data-motion-index"));
  const ex = (n.executors || [])[index];
  if (!ex) return;
  const motion = normalizeMotion(ex.motion) || {
    mode: "", target: null, unit: "", position_ref: null, speed: null,
    confirm_detection: null, stop_detection: null
  };
  if (field === "mode") {
    motion.mode = target.value === "position" || target.value === "velocity" ? target.value : "";
    if (motion.mode === "position" && !String(motion.unit || "").trim()) motion.unit = "mm";
    // 走速度没有"位置"概念 → 已存的「同一位置」答案一起清掉，数据不留给 agent 误读
    if (motion.mode === "velocity" && n.flow && n.flow.same_position !== null && n.flow.same_position !== undefined) {
      n.flow.same_position = null;
    }
  } else if (field === "target" || field === "speed") {
    const parsed = cleanFreeNumber(target.value);
    if (target.value.trim() !== "" && parsed === null) return;
    motion[field] = parsed;
  } else if (field === "speed_source") {
    motion.speed_source = target.value === "register" ? "register" : "";
  } else if (field === "speed_register") {
    motion.speed_register = target.value.trim();
  } else if (field === "unit") {
    motion.unit = target.value.trim();
  } else if (field === "position_ref") {
    motion.position_ref = target.value === "absolute" || target.value === "relative" ? target.value : null;
  } else {
    return;
  }
  commitServoMotion(n, index, motion);
  const card = target.closest ? target.closest("[data-motion-card]") : null;
  if (field === "mode") {
    applyMotionModeVisibility(card, motion.mode);
    // 运行方式变了，「是否同一位置」的显隐可能跟着变（走速度 → 收起）
    showEl(el("same-position-section"), sectionRuleFor(n).samePosition);
    if (motion.mode === "position") {
      const unitInput = card ? card.querySelector('[data-motion-field="unit"]') : null;
      if (unitInput && !unitInput.value) unitInput.value = motion.unit || "mm";
    }
  } else if (field === "speed_source") {
    applyMotionRegisterVisibility(card, motion.speed_source);
  }
}

// 速度来源选「由寄存器设定」→ 露出寄存器/说明文本框；固定值 → 收起
function applyMotionRegisterVisibility(card, source) {
  if (!card) return;
  const reg = card.querySelector("[data-motion-register]");
  if (reg) reg.style.display = source === "register" ? "block" : "none";
}

function libraryList(kind) {
  const key = kind === "exec" ? "executors" : "detections";
  return Array.isArray(typeLibrary[key]) ? typeLibrary[key] : [];
}

function findLibraryType(kind, typeValue) {
  const text = asStr(typeValue);
  if (text.indexOf("custom:") !== 0) return null;
  const id = text.slice("custom:".length);
  const list = libraryList(kind);
  for (let i = 0; i < list.length; i++) {
    if (list[i] && list[i].id === id) return list[i];
  }
  return null;
}

function executorTypeOptions(current) {
  const opts = EXECUTOR_TYPE_OPTIONS.slice();
  libraryList("exec").forEach(function (item) {
    if (!item || !item.id) return;
    opts.splice(opts.length - 1, 0, ["custom:" + item.id, item.name || item.id]);
  });
  if (current && LEGACY_EXECUTOR_LABELS[current]) {
    opts.splice(1, 0, [current, LEGACY_EXECUTOR_LABELS[current] + "（旧类型）"]);
  }
  opts.push([NEW_TYPE_VALUE, "＋ 新建类型…"]);
  return opts;
}

function detectionTypeOptions() {
  const opts = DETECTION_TYPE_OPTIONS.slice();
  libraryList("detect").forEach(function (item) {
    if (!item || !item.id) return;
    opts.splice(opts.length - 1, 0, ["custom:" + item.id, item.name || item.id]);
  });
  opts.push([NEW_TYPE_VALUE, "＋ 新建类型…"]);
  return opts;
}

function specTextRow(labelText, key, value, placeholder) {
  const wrap = textField(labelText, "spec_" + key, value || "", placeholder || "");
  wrap.setAttribute("data-spec-row", key);
  const inp = wrap.querySelector("input");
  if (inp) inp.setAttribute("data-spec", key);
  return wrap;
}

function specSelectRow(labelText, key, options, value) {
  const wrap = selectField(labelText, "spec_" + key, options, value || "");
  wrap.setAttribute("data-spec-row", key);
  const sel = wrap.querySelector("select");
  if (sel) sel.setAttribute("data-spec", key);
  return wrap;
}

function vacuumBreakMode(spec) {
  if (spec && spec.break_only === true) return "break_only";
  if (spec && spec.vacuum_break === true) return "builtin";
  return "";
}

function specCheckRow(labelText, key, checked) {
  const lab = document.createElement("label");
  lab.className = "exec-io-choice";
  lab.setAttribute("data-spec-row", key);
  const inp = document.createElement("input");
  inp.type = "checkbox";
  inp.setAttribute("data-spec", key);
  inp.checked = checked === true;
  lab.appendChild(inp);
  lab.appendChild(document.createTextNode(" " + labelText));
  return lab;
}

function buildSpecFields(item) {
  const box = document.createElement("div");
  box.setAttribute("data-role", "spec-fields");
  const spec = (item && item.spec) || {};
  box.appendChild(specTextRow("控制器型号", "controller_model", spec.controller_model, "控制器或驱动器型号"));
  box.appendChild(specSelectRow("控制方式", "actuator_mode", [
    ["", "（未选择）"], ["comm", "通讯"], ["pulse", "脉冲"], ["discrete", "开关量"]
  ], spec.actuator_mode));
  box.appendChild(specTextRow("功率", "power", spec.power, "如 0.75kW"));
  box.appendChild(specSelectRow("调速方式", "speed_mode", [
    ["", "（未选择）"], ["multi", "多段速端子"], ["analog", "模拟量"], ["comm", "通讯"]
  ], spec.speed_mode));
  box.appendChild(specCheckRow("正反转", "reversible", spec.reversible));
  box.appendChild(specCheckRow("故障信号", "fault_signal", spec.fault_signal));
  box.appendChild(specSelectRow("转向", "direction_mode", [
    ["", "（未选择）"], ["single", "单向"], ["reversible", "正反转"]
  ], spec.direction_mode));
  box.appendChild(specCheckRow("热继电器", "thermal_relay", spec.thermal_relay));
  box.appendChild(specTextRow("电压", "voltage", spec.voltage, "如 220V"));
  box.appendChild(specSelectRow("控温方式", "temp_control", [
    ["", "（未选择）"], ["meter", "温控表"], ["plc", "PLC"]
  ], spec.temp_control));
  box.appendChild(specCheckRow("原点", "home", spec.home));
  box.appendChild(specCheckRow("调速", "speed_adjust", spec.speed_adjust));
  box.appendChild(specCheckRow("真空检测", "vacuum_detect", spec.vacuum_detect));
  box.appendChild(specSelectRow("破真空", "vacuum_break_mode", [
    ["", "无"],
    ["builtin", "吸盘自带破真空"],
    ["break_only", "单独的破真空阀"]
  ], vacuumBreakMode(spec)));
  box.appendChild(specTextRow("A端名称", "end_a_name", spec.end_a_name, "伸出"));
  box.appendChild(specTextRow("B端名称", "end_b_name", spec.end_b_name, "缩回"));
  box.appendChild(specCheckRow("温度到达信号", "temp_reached", spec.temp_reached));
  box.appendChild(specCheckRow("带刹车", "has_brake", spec.has_brake));
  return box;
}

function cylinderComponentOf(all, node) {
  const list = Array.isArray(all) ? all : [];
  const byId = {};
  list.forEach(function (item) {
    if (item && item.node_id !== undefined && item.node_id !== null) byId[item.node_id] = item.node_id;
  });
  if (!node || byId[node.node_id] === undefined) return node ? [node] : [];
  function find(id) {
    while (byId[id] !== id) { byId[id] = byId[byId[id]]; id = byId[id]; }
    return id;
  }
  list.forEach(function (item) {
    if (!item || !item.flow) return;
    const rel = item.flow.related_action_id;
    if (rel === null || rel === undefined || rel === "" || byId[rel] === undefined || rel === item.node_id) return;
    byId[find(item.node_id)] = find(rel);
  });
  const root = find(node.node_id);
  return list.filter(function (item) { return item && byId[item.node_id] !== undefined && find(item.node_id) === root; });
}

function cylinderEndLabels(executor) {
  const spec = (executor && executor.spec) || {};
  return {
    extend: asStr(spec.end_a_name).trim() || CYLINDER_END_DEFAULT.extend,
    retract: asStr(spec.end_b_name).trim() || CYLINDER_END_DEFAULT.retract
  };
}

function whichCylinderEnd(item, labels) {
  if (!item) return "";
  if (item.cylinder_end === "extend" || item.cylinder_end === "retract") return item.cylinder_end;
  const alias = asStr(item.signal_alias).trim();
  if (item.type !== "磁性开关" || !alias) return "";
  const use = labels || { extend: CYLINDER_END_DEFAULT.extend, retract: CYLINDER_END_DEFAULT.retract };
  const ranked = ["extend", "retract"].slice().sort(function (a, b) {
    return asStr(use[b]).length - asStr(use[a]).length;
  });
  for (let i = 0; i < ranked.length; i++) {
    const label = asStr(use[ranked[i]]).trim();
    if (label && alias.endsWith(label + "到位")) return ranked[i];
  }
  const configured = {};
  configured[asStr(use.extend).trim()] = true;
  configured[asStr(use.retract).trim()] = true;
  const ends = ["extend", "retract"];
  for (let e = 0; e < ends.length; e++) {
    const words = CYLINDER_END_ALIASES[ends[e]].slice().sort(function (a, b) { return b.length - a.length; });
    for (let w = 0; w < words.length; w++) {
      if (configured[words[w]]) continue;
      if (alias.endsWith(words[w] + "到位")) return ends[e];
    }
  }
  return "";
}

function detectionIsCylinderEnd(item, end, labels) {
  if (end !== "extend" && end !== "retract") return false;
  return whichCylinderEnd(item, labels) === end;
}

function componentCylinder(node) {
  if (node && isLinkedNode(node) && followedExecType(node) !== "cylinder") return null;
  const group = cylinderComponentOf(nodes, node);
  let chosen = null;
  for (let i = 0; i < group.length; i++) {
    if (isLinkedNode(group[i]) && followedExecType(group[i]) !== "cylinder") continue;
    const list = group[i].executors || [];
    for (let j = 0; j < list.length; j++) {
      if (!list[j] || list[j].type !== "cylinder") continue;
      chosen = list[j];
      const spec = list[j].spec || {};
      if (asStr(spec.end_a_name).trim() || asStr(spec.end_b_name).trim()) return list[j];
    }
  }
  return chosen;
}

function cylinderEndPresent(node, end) {
  const labels = cylinderEndLabels(componentCylinder(node));
  const group = cylinderComponentOf(nodes, node);
  for (let i = 0; i < group.length; i++) {
    const dets = group[i].detections || [];
    for (let j = 0; j < dets.length; j++) {
      if (detectionIsCylinderEnd(dets[j], end, labels)) return true;
    }
  }
  return false;
}

function hasCjk(text) {
  return /[\u4e00-\u9fff]/.test(text);
}

function stripEndWords(text, labels) {
  let out = asStr(text).trim();
  const words = CYLINDER_END_STRIP.slice();
  if (labels) {
    if (labels.extend && words.indexOf(labels.extend) < 0) words.push(labels.extend);
    if (labels.retract && words.indexOf(labels.retract) < 0) words.push(labels.retract);
  }
  words.sort(function (a, b) { return b.length - a.length; });
  let changed = true;
  while (changed && out) {
    changed = false;
    for (let i = 0; i < words.length; i++) {
      const word = words[i];
      if (!word) continue;
      const suffixes = [word + "到位", word];
      for (let s = 0; s < suffixes.length; s++) {
        if (out.length > suffixes[s].length && out.endsWith(suffixes[s])) {
          out = out.slice(0, out.length - suffixes[s].length).replace(/[\s\-_]+$/, "");
          changed = true;
          break;
        }
      }
      if (changed) break;
    }
  }
  return out;
}

function executorDeviceName(executor) {
  return asStr(executor && executor.device_name).trim();
}

function rootNodeOf(node) {
  const seen = {};
  let current = node;
  while (current && current.flow) {
    const id = current.node_id;
    if (id !== undefined && id !== null && seen[id]) break;
    if (id !== undefined && id !== null) seen[id] = true;
    const related = current.flow.related_action_id;
    if (related === null || related === undefined || related === "") break;
    const next = findNode(related);
    if (!next || next === current) break;
    current = next;
  }
  return current;
}

function rootDeviceName(node) {
  const root = rootNodeOf(node);
  const list = (root && root.executors) || [];
  for (let i = 0; i < list.length; i++) {
    const name = executorDeviceName(list[i]);
    if (name) return name;
  }
  return "";
}

// 关联步存的类型改成链尾的类型。只改 type，检测和方向留着。返回改过的 node_id。
function alignLinkedExecutorTypes() {
  const changed = [];
  nodes.forEach(function (node) {
    if (!node || node.type !== "step" || !isLinkedNode(node)) return;
    const root = rootNodeOf(node);
    if (!root || root === node) return;
    const rootType = firstExecType(root);
    if (!rootType || !Array.isArray(node.executors)) return;
    let dirty = false;
    node.executors.forEach(function (ex) {
      if (!ex || !ex.type || ex.type === rootType) return;
      ex.type = rootType;
      dirty = true;
    });
    if (dirty) changed.push(node.node_id);
  });
  return changed;
}

function healLinkedExecutorTypes() {
  alignLinkedExecutorTypes().forEach(function (id) { syncNodeAll(id); });
}

function cylinderAliasPrefix(node, executor, labels) {
  const ex = executor || {};
  const named = rootDeviceName(node) || executorDeviceName(ex);
  let deviceName = "";
  if (typeof deviceById === "function") {
    const dev = deviceById(ex.device_id);
    if (dev) deviceName = asStr(dev.name).trim();
  }
  const model = asStr(ex.model).trim();
  const step = asStr(node && node.name).trim();
  const picked = named ? named
    : ((deviceName && hasCjk(deviceName)) ? deviceName
      : ((model && hasCjk(model)) ? model : step));
  return stripEndWords(picked, labels) || "气缸";
}

function cylinderEndAlias(node, executor, end) {
  const labels = cylinderEndLabels(executor);
  const name = labels[end] || CYLINDER_END_DEFAULT[end] || "";
  return cylinderAliasPrefix(node, executor, labels) + name + "到位";
}

function toggleCylinderEnd(node, end, checked) {
  const touched = [];
  if (!node || (end !== "extend" && end !== "retract")) return touched;
  const cylinder = componentCylinder(node);
  const labels = cylinderEndLabels(cylinder);
  if (checked) {
    if (cylinderEndPresent(node, end)) return touched;
    if (!Array.isArray(node.detections)) node.detections = [];
    node.detections.push(normalizeDetectionItem({
      type: "磁性开关",
      signal_alias: cylinderEndAlias(node, cylinder, end),
      signal_type: "DI常开",
      cylinder_end: end
    }));
    touched.push(node.node_id);
    return touched;
  }
  cylinderComponentOf(nodes, node).forEach(function (member) {
    if (!Array.isArray(member.detections)) return;
    const before = member.detections.length;
    member.detections = member.detections.filter(function (item) {
      return !(item && item.cylinder_end === end);
    });
    if (member.detections.length !== before) touched.push(member.node_id);
  });
  return touched;
}

function cylinderForDirection(node) {
  return componentCylinder(node);
}

function anchorCylinderEnd(node, labels) {
  const ref = node && node.flow ? findNode(node.flow.related_action_id) : null;
  const dets = (ref && ref.detections) || [];
  const hits = [];
  for (let i = 0; i < dets.length; i++) {
    const end = whichCylinderEnd(dets[i], labels);
    if (end && hits.indexOf(end) < 0) hits.push(end);
  }
  return hits.length === 1 ? hits[0] : "extend";
}

function isCylinderLinkedNode(node) {
  if (!node || node.type !== "step" || !isLinkedNode(node)) return false;
  return followedExecType(node) === "cylinder";
}

function isHeaterWaitNode(node) {
  if (!node || !isLinkedNode(node)) return false;
  if (node.type !== "decision" && node.function !== "status_feedback") return false;
  return firstExecType(rootNodeOf(node)) === "heater";
}

function heaterDisplayName(node) {
  const name = asStr(node && node.name).trim();
  if (name) return name;
  const list = (node && node.executors) || [];
  for (let i = 0; i < list.length; i++) {
    if (list[i] && list[i].type === "heater" && asStr(list[i].model).trim()) return asStr(list[i].model).trim();
  }
  return "加热";
}

function cylinderSourceLabel(executor) {
  const model = asStr(executor && executor.model).trim();
  if (model) return model;
  return "气缸";
}

function findEndAlias(node, end, labels) {
  const group = cylinderComponentOf(nodes, node);
  for (let i = 0; i < group.length; i++) {
    const dets = group[i].detections || [];
    for (let j = 0; j < dets.length; j++) {
      if (whichCylinderEnd(dets[j], labels) !== end) continue;
      const alias = asStr(dets[j].signal_alias).trim();
      if (alias) return alias;
    }
  }
  return "";
}

function linkedWaitText(node) {
  if (!node || !isLinkedNode(node)) return "";
  const ref = findNode(node.flow.related_action_id);
  if (isHeaterWaitNode(node)) return "等待：" + heaterDisplayName(ref) + "温度到达";
  // 检测复用：引用别的检测步的开关 —— 显示同一个开关来自哪一步
  if (node.function === "status_feedback" && ref && ref.function === "status_feedback") {
    const first = (Array.isArray(ref.detections) && ref.detections[0]) || {};
    const alias = first.signal_alias || ref.name || "";
    return "检测：" + (alias ? "「" + alias + "」" : "") + "与 #" + ref.node_id + " " + (ref.name || "") + " 为同一个开关（同一路输入点，不重复计）";
  }
  if (!isCylinderLinkedNode(node)) return "";
  const cylinder = componentCylinder(node) || firstExecOf(ref);
  const labels = cylinderEndLabels(cylinder);
  const source = cylinderSourceLabel(cylinder);
  const direction = node.flow.action_direction;
  if (direction !== "same" && direction !== "reverse") {
    return "已关联气缸 " + source + "。选择动作方向后，这里显示要等的到位信号。";
  }
  const anchor = anchorCylinderEnd(node, labels);
  const end = direction === "reverse" ? (anchor === "extend" ? "retract" : "extend") : anchor;
  const alias = findEndAlias(node, end, labels) || cylinderEndAlias(ref || node, cylinder, end);
  return "等待：" + alias + "（来自气缸 " + source + "）";
}

function endDetectCaption(end, labels) {
  return (labels[end] || CYLINDER_END_DEFAULT[end]) + "检测";
}

function refreshCylinderEndCaptions(card) {
  if (!card) return;
  const labels = {
    extend: asStr((card.querySelector('[data-spec="end_a_name"]') || {}).value).trim() || CYLINDER_END_DEFAULT.extend,
    retract: asStr((card.querySelector('[data-spec="end_b_name"]') || {}).value).trim() || CYLINDER_END_DEFAULT.retract
  };
  card.querySelectorAll("[data-end-caption]").forEach(function (span) {
    const end = span.getAttribute("data-end-caption");
    span.textContent = " " + endDetectCaption(end, labels);
  });
}

function buildCylinderEnds(node, item) {
  const box = document.createElement("div");
  box.className = "exec-io-box";
  box.setAttribute("data-role", "cylinder-ends");
  const labels = cylinderEndLabels(componentCylinder(node) || item);
  const hint = document.createElement("p");
  hint.className = "exec-io-hint";
  hint.textContent = "勾上就按端名称给这一台加一条磁性开关。已经有「上升到位」「下降到位」这类别名时不再加一条，输入点也不重复算。";
  box.appendChild(hint);
  [["extend", "伸出检测"], ["retract", "缩回检测"]].forEach(function (pair) {
    const lab = document.createElement("label");
    lab.className = "exec-io-choice";
    const inp = document.createElement("input");
    inp.type = "checkbox";
    inp.setAttribute("data-field", "cylinder_" + pair[0]);
    inp.checked = cylinderEndPresent(node, pair[0]);
    const caption = document.createElement("span");
    caption.setAttribute("data-end-caption", pair[0]);
    caption.textContent = " " + endDetectCaption(pair[0], labels);
    lab.appendChild(inp);
    lab.appendChild(caption);
    box.appendChild(lab);
  });
  return box;
}

function buildCustomValueFields(kind, item) {
  const box = document.createElement("div");
  box.setAttribute("data-role", "custom-fields");
  const lib = findLibraryType(kind, item && item.type);
  const values = (item && item.fields) || {};
  if (lib && Array.isArray(lib.fields)) {
    lib.fields.forEach(function (field) {
      const value = values[field.key];
      let row;
      if (field.kind === "select") {
        const opts = [["", "（未选择）"]].concat((field.options || []).map(function (opt) { return [opt, opt]; }));
        row = selectField(field.label, "field_" + field.key, opts, value || "");
      } else {
        row = textField(field.label, "field_" + field.key, value === undefined || value === null ? "" : value, "");
        if (field.kind === "number") {
          const inp = row.querySelector("input");
          if (inp) inp.type = "number";
        }
      }
      row.setAttribute("data-custom-field", field.key);
      box.appendChild(row);
    });
  }
  box.style.display = "none";
  return box;
}

function newTypeFieldRow() {
  const row = document.createElement("div");
  row.className = "exec-param-row";
  row.setAttribute("data-new-field", "1");
  const name = document.createElement("input");
  name.type = "text";
  name.placeholder = "字段名";
  name.setAttribute("data-new-label", "1");
  const kind = document.createElement("select");
  kind.setAttribute("data-new-kind", "1");
  fillSelect(kind, [["text", "文本"], ["number", "数字"], ["select", "选项"]], "text");
  const options = document.createElement("input");
  options.type = "text";
  options.placeholder = "选项用逗号分开";
  options.setAttribute("data-new-options", "1");
  options.style.display = "none";
  row.appendChild(name);
  row.appendChild(kind);
  row.appendChild(options);
  return row;
}

function buildNewTypeForm(kind) {
  const box = document.createElement("div");
  box.setAttribute("data-role", "new-type");
  box.className = "exec-io-box";
  box.style.display = "none";
  const title = document.createElement("div");
  title.className = "exec-io-title";
  title.textContent = "新建类型";
  box.appendChild(title);
  box.appendChild(textField("类型名称", "new_type_name", "", kind === "exec" ? "如 摆动缸" : "如 色标传感器"));
  if (kind === "exec") {
    box.appendChild(textField("输入点数 DI", "new_type_di", "0", "0"));
    box.appendChild(textField("输出点数 DO", "new_type_do", "1", "1"));
    const di = box.querySelector('[data-field="new_type_di"]');
    const dout = box.querySelector('[data-field="new_type_do"]');
    if (di) di.type = "number";
    if (dout) dout.type = "number";
  }
  const fields = document.createElement("div");
  fields.setAttribute("data-new-fields", "1");
  fields.appendChild(newTypeFieldRow());
  box.appendChild(fields);
  const add = document.createElement("button");
  add.type = "button";
  add.className = "btn-add-param";
  add.setAttribute("data-add-type-field", kind);
  add.textContent = "+ 添加字段";
  box.appendChild(add);
  const save = document.createElement("button");
  save.type = "button";
  save.className = "btn-add-item";
  save.setAttribute("data-save-type", kind);
  save.textContent = "保存到类型库";
  box.appendChild(save);
  return box;
}

function legacyTypeNote() {
  const p = document.createElement("p");
  p.className = "exec-io-hint";
  p.setAttribute("data-role", "legacy");
  p.textContent = "这是旧类型，新的步骤里不再提供。不改的话，型号和点数都保持原样。";
  p.style.display = "none";
  return p;
}

function showRow(node, on) {
  if (node) node.style.display = on ? "" : "none";
}

function applyExecCardRules(card) {
  if (!card) return;
  const sel = card.querySelector('[data-field="type"]');
  const selected = sel ? sel.value : "";
  const isNew = selected === NEW_TYPE_VALUE;
  const isFree = selected === CUSTOM_TYPE_VALUE;
  const type = (isNew || isFree) ? "" : selected;
  const rule = EXEC_CARD_RULES[type] || null;
  const custom = findLibraryType("exec", type);
  const model = card.querySelector('[data-role="model"]');
  const showModel = !isNew && !custom && ((rule && rule.model) || (!rule && !!type));
  showRow(model, showModel);
  if (model && rule && rule.model) {
    const label = model.querySelector("label");
    if (label) label.textContent = rule.model;
  }
  showRow(card.querySelector('[data-role="control"]'), !isNew && !!(rule && rule.control));
  showRow(card.querySelector('[data-role="legacy"]'), !!(rule && rule.legacy));
  showRow(card.querySelector('[data-role="cylinder-ends"]'), !isNew && !!(rule && rule.ends));
  const hint = card.querySelector('[data-role="type-hint"]');
  showRow(hint, !isNew && !!(rule && rule.hint));
  if (hint) hint.textContent = rule && rule.hint ? rule.hint : "";
  const specKeys = (rule && rule.spec) || [];
  card.querySelectorAll("[data-spec-row]").forEach(function (row) {
    showRow(row, !isNew && !custom && specKeys.indexOf(row.getAttribute("data-spec-row")) >= 0);
  });
  showRow(card.querySelector("[data-io]"), !isNew && !custom && !!(rule && rule.io));
  const showParams = isFree || (!isNew && !custom && !rule && !!type);
  showRow(card.querySelector("[data-params-label]"), showParams);
  showRow(card.querySelector("[data-params]"), showParams);
  showRow(card.querySelector('[data-role="custom-fields"]'), !!custom && !isNew);
  showRow(card.querySelector('[data-role="new-type"]'), isNew);
  const customInp = card.querySelector('[data-field="type_custom"]');
  const customWrap = customInp ? (customInp.closest(".dev-field") || customInp.parentElement) : null;
  showRow(customWrap, isFree);
}

function buildExecCard(item, index) {
  const card = document.createElement("div");
  card.className = "dev-card";
  card.setAttribute("data-kind", "exec");
  card.setAttribute("data-index", String(index));
  card.appendChild(cardHead("动作", index, "exec"));
  const n = findNode(selectedNodeId);
  card.appendChild(typeField("exec", executorTypeOptions(item.type), item.type, STORE_KEY_EXEC_TYPES));
  card.appendChild(customTypeField("exec", item.type, typeSelIsCustom(card)));
  card.appendChild(textField("器件名称", "device_name", item.device_name, "如 取袋气缸 / 移袋气缸 / 取袋吸盘", "device-name"));
  card.appendChild(legacyTypeNote());
  card.appendChild(textField("型号", "model", item.model, "如 SMC CXSP20-xx", "model"));
  card.appendChild(selectField("控制模式", "control_mode", [
    ["", "（未选择）"], ["单电控", "单电控"], ["双电控", "双电控"]
  ], item.control_mode, "control"));
  card.appendChild(buildSpecFields(item));
  card.appendChild(buildCylinderEnds(n, item));
  const hint = document.createElement("p");
  hint.className = "exec-io-hint";
  hint.setAttribute("data-role", "type-hint");
  card.appendChild(hint);

  const ioBox = document.createElement("div");
  ioBox.className = "exec-io-box";
  ioBox.setAttribute("data-io", "1");
  card.appendChild(ioBox);
  card.appendChild(buildCustomValueFields("exec", item));
  card.appendChild(buildNewTypeForm("exec"));

  const paramsLabel = document.createElement("label");
  paramsLabel.textContent = "参数";
  const paramsBox = document.createElement("div");
  paramsBox.className = "dev-params";
  paramsBox.setAttribute("data-params", "1");
  paramsLabel.setAttribute("data-params-label", "1");
  card.appendChild(paramsLabel);
  card.appendChild(paramsBox);
  buildParamsUI(paramsBox, paramsLabel, item.parameters, currentExecTypeOfCard(card, item.type));
  fillIoBox(ioBox, card, item);
  applyExecCardRules(card);
  return card;
}

// 卡片上的类型下拉是否停在「其他（自定义）」这个哨兵值上
function typeSelIsCustom(card) {
  const sel = card ? card.querySelector('[data-field="type"]') : null;
  return !!sel && sel.value === CUSTOM_TYPE_VALUE;
}

// ---------------------------------------------------------------- 检测元件卡片

function buildDetectCard(item, index) {
  const card = document.createElement("div");
  card.className = "dev-card";
  card.setAttribute("data-kind", "detect");
  card.setAttribute("data-index", String(index));
  card.appendChild(cardHead("反馈", index, "detect"));
  card.appendChild(typeField("detect", detectionTypeOptions(), item.type, STORE_KEY_DETECT_TYPES));
  card.appendChild(customTypeField("detect", item.type, typeSelIsCustom(card)));
  card.appendChild(textField("型号", "part_model", item.part_model, "如 SZY5-S1-A", "model"));
  card.appendChild(textField("信号别名", "signal_alias", item.signal_alias, "如 DS-B-下降", "alias"));
  card.appendChild(selectField("信号类型", "signal_type", DETECTION_SIGNAL_TYPE_OPTIONS, item.signal_type, "signal"));
  DETECTION_DETAIL_FIELDS.forEach(function (key) {
    card.appendChild(detectionDetailField(key, item));
  });
  card.appendChild(detectionNumberField("heater_unit_count", "加热单元数量", item, 1, "1", "几套加热共用这 1 个温度到达信号，不按套数另加输入点。"));
  card.appendChild(detectionNumberField("unit_power_w", "单根功率(W)", item, 600, "any", "可留空，按 600W 计。"));
  card.appendChild(buildCustomValueFields("detect", item));
  card.appendChild(buildNewTypeForm("detect"));
  applyDetectionDetails(card, currentDetectTypeOfCard(card, item.type));
  return card;
}

function detectionNumberField(key, labelText, item, fallback, step, hintText) {
  const wrap = fieldWrap(labelText);
  wrap.setAttribute("data-detail", key);
  const inp = document.createElement("input");
  inp.type = "number";
  inp.min = key === "heater_unit_count" ? "1" : "0";
  inp.step = step;
  inp.setAttribute("data-field", key);
  const parsed = key === "heater_unit_count"
    ? cleanPositiveInt(item && item[key])
    : cleanPositiveNumber(item && item[key]);
  inp.value = parsed === null ? String(fallback) : String(parsed);
  inp.placeholder = String(fallback);
  wrap.appendChild(inp);
  if (hintText) {
    const hint = document.createElement("small");
    hint.textContent = hintText;
    wrap.appendChild(hint);
  }
  return wrap;
}

function detectionDetailField(key, item) {
  const spec = DETECTION_FIELD_SPEC[key] || { label: key };
  const wrap = spec.options
    ? selectField(spec.label, key, spec.options, item ? item[key] : "")
    : textField(spec.label, key, item ? item[key] : "", spec.placeholder || "");
  wrap.setAttribute("data-detail", key);
  return wrap;
}

function applyDetectionDetails(card, type) {
  if (!card) return;
  const sel = card.querySelector('[data-field="type"]');
  const selected = sel ? sel.value : "";
  const isNew = selected === NEW_TYPE_VALUE;
  const custom = findLibraryType("detect", type);
  const show = {};
  if (!isNew && !custom) detectionDetailKeys(type).forEach(function (key) { show[key] = true; });
  const rows = card.querySelectorAll("[data-detail]");
  for (let i = 0; i < rows.length; i++) {
    const key = rows[i].getAttribute("data-detail");
    rows[i].style.display = show[key] ? "" : "none";
  }
  ["model", "alias", "signal"].forEach(function (role) {
    showRow(card.querySelector('[data-role="' + role + '"]'), !isNew);
  });
  showRow(card.querySelector('[data-role="custom-fields"]'), !!custom && !isNew);
  showRow(card.querySelector('[data-role="new-type"]'), isNew);
}

function detailBagFromCard(card, prior) {
  const bag = {};
  for (let i = 0; i < DETECTION_DETAIL_FIELDS.length; i++) {
    const key = DETECTION_DETAIL_FIELDS[i];
    const input = card ? card.querySelector('[data-field="' + key + '"]') : null;
    bag[key] = input ? asStr(input.value).trim() : asStr(prior && prior[key]).trim();
  }
  if (prior && prior.legacy_executor) bag.legacy_executor = prior.legacy_executor;
  return bag;
}

// ---------------------------------------------------------------- 卡片列表渲染 / 收集

let cardPanelNodeId = null;    // 当前卡片列表对应哪个节点
let cardPanelToken = -1;       // 对应的器件库版本号
let cardPanelTypeToken = -1;   // 自定义类型库版本号
// 列表整体重建期间，被拆掉的旧输入框会抛一次 change（失焦触发），
// 它读到的是「拆除前」的 DOM —— 若被委托监听接住就会把旧值回写进模型，
// 表现为「界面上删掉了，但存进去的还在」。用闸门把重建期间的噪声事件挡掉。
const listRendering = { exec: false, detect: false };

function cardListEl(kind) {
  return el(kind === "exec" ? "executors-list" : "detections-list");
}

function renderDeviceCards(kind) {
  const isExec = kind === "exec";
  const listEl = cardListEl(kind);
  if (!listEl) return;
  const n = findNode(selectedNodeId);
  const items = n ? (isExec ? n.executors : n.detections) : [];
  const arr = Array.isArray(items) ? items : [];

  listRendering[kind] = true;
  try {
    listEl.innerHTML = "";
    if (!arr.length) {
      const p = document.createElement("p");
      p.className = "dev-card-empty";
      p.textContent = isExec ? "暂无动作" : "暂无反馈";
      listEl.appendChild(p);
      return;
    }
    arr.forEach(function (item, i) {
      listEl.appendChild(isExec ? buildExecCard(item, i) : buildDetectCard(item, i));
    });
  } finally {
    listRendering[kind] = false;
  }
}

function cardFieldValue(card, field) {
  const e = card ? card.querySelector('[data-field="' + field + '"]') : null;
  return e ? asStr(e.value) : "";
}

// 卡片上真实写在数据里的类型：下拉选了「其他」时以自由文本框为准
function currentExecTypeOfCard(card, fallback) {
  const sel = card ? card.querySelector('[data-field="type"]') : null;
  if (!sel) return fallback || "";
  if (sel.value === NEW_TYPE_VALUE) return fallback || "";
  if (sel.value === CUSTOM_TYPE_VALUE) return cardFieldValue(card, "type_custom").trim();
  return asStr(sel.value);
}

function currentDetectTypeOfCard(card, fallback) {
  const sel = card ? card.querySelector('[data-field="type"]') : null;
  if (!sel) return fallback || "";
  if (sel.value === NEW_TYPE_VALUE) return fallback || "";
  if (sel.value === CUSTOM_TYPE_VALUE) return cardFieldValue(card, "type_custom").trim();
  return asStr(sel.value);
}

// 运行方式不在动作卡片的 DOM 里。从卡片重读时把内存里的 motion 带回，避免被空表单冲掉。
function carryMotion(item, prior) {
  const motion = normalizeMotion(prior && prior.motion);
  if (motion) item.motion = motion;
  else delete item.motion;
  return item;
}

// DOM → executors[]。prev 用于「引用已失效」时保留原镜像值。
// 列表还没画出来时这里会得到 []。调用方必须先确认卡片正对着当前节点，禁止用这个空数组覆盖。
function collectSpec(card, prior) {
  const spec = Object.assign({}, (prior && prior.spec) || {});
  if (!card) return cleanSpec(spec);
  const modeRow = card.querySelector('[data-spec-row="vacuum_break_mode"]');
  const modeVisible = !!(modeRow && modeRow.style.display !== "none");
  card.querySelectorAll("[data-spec]").forEach(function (inp) {
    const row = inp.closest("[data-spec-row]");
    if (row && row.style.display === "none") return;
    const key = inp.getAttribute("data-spec");
    if (!key || key === "vacuum_break_mode") return;
    if (inp.type === "checkbox") spec[key] = inp.checked === true;
    else {
      const text = asStr(inp.value).trim();
      if (text) spec[key] = text;
      else delete spec[key];
    }
  });
  if (modeVisible) {
    const modeEl = modeRow.querySelector('[data-spec="vacuum_break_mode"]');
    const mode = modeEl ? modeEl.value : "";
    delete spec.vacuum_break;
    delete spec.break_only;
    delete spec.vacuum_break_mode;
    if (mode === "builtin") spec.vacuum_break = true;
    if (mode === "break_only") {
      spec.break_only = true;
      spec.vacuum_break = true;
    }
  }
  return cleanSpec(spec);
}

function collectFields(card, prior) {
  const fields = Object.assign({}, (prior && prior.fields) || {});
  if (!card) return cleanFieldBag(fields);
  const box = card.querySelector('[data-role="custom-fields"]');
  if (!box || box.style.display === "none") return cleanFieldBag(fields);
  box.querySelectorAll("[data-custom-field]").forEach(function (row) {
    const key = row.getAttribute("data-custom-field");
    const inp = row.querySelector("[data-field]");
    if (!key || !inp) return;
    if (inp.type === "number") {
      if (inp.value === "") delete fields[key];
      else {
        const num = Number(inp.value);
        fields[key] = isFinite(num) ? num : inp.value;
      }
    } else {
      const text = asStr(inp.value).trim();
      if (text) fields[key] = text;
      else delete fields[key];
    }
  });
  return cleanFieldBag(fields);
}

function collectExecutors(prev) {
  const listEl = cardListEl("exec");
  if (!listEl) return [];
  const cards = listEl.querySelectorAll('.dev-card[data-kind="exec"]');
  const prior = Array.isArray(prev) ? prev : [];
  const out = [];
  for (let i = 0; i < cards.length; i++) {
    const card = cards[i];
    const priorItem = prior[i] || {};
    // 引用器件的下拉已经拿掉。旧文件里的 device_id 和镜像字段留着，不在这里清掉。
    const spec = collectSpec(card, priorItem);
    const fields = collectFields(card, priorItem);
    const nameInput = card.querySelector('[data-field="device_name"]');
    const item = {
      device_id: asStr(priorItem.device_id).trim(),
      type: currentExecTypeOfCard(card, priorItem.type),
      model: cardFieldValue(card, "model").trim(),
      device_name: nameInput ? asStr(nameInput.value).trim() : asStr(priorItem.device_name).trim(),
      parameters: collectParams(card.querySelector('[data-params="1"]'), priorItem.parameters),
      control_mode: cardFieldValue(card, "control_mode")
    };
    if (spec) item.spec = spec;
    if (fields) item.fields = fields;
    out.push(carryMotion(attachIo(card, priorItem, item), priorItem));
  }
  return out;
}

// DOM → detections[]
function collectDetections(prev) {
  const listEl = cardListEl("detect");
  if (!listEl) return [];
  const cards = listEl.querySelectorAll('.dev-card[data-kind="detect"]');
  const prior = Array.isArray(prev) ? prev : [];
  const out = [];
  for (let i = 0; i < cards.length; i++) {
    const card = cards[i];
    const priorItem = prior[i] || {};
    const details = detailBagFromCard(card, priorItem);
    const fields = collectFields(card, priorItem);
    const payload = Object.assign({}, details, {
      device_id: asStr(priorItem.device_id).trim(),
      type: currentDetectTypeOfCard(card, priorItem.type),
      part_model: cardFieldValue(card, "part_model").trim(),
      signal_alias: cardFieldValue(card, "signal_alias").trim(),
      signal_type: cardFieldValue(card, "signal_type"),
      cylinder_end: priorItem.cylinder_end,
      fields: fields || undefined,
      legacy_executor: priorItem.legacy_executor
    });
    ["heater_unit_count", "unit_power_w"].forEach(function (key) {
      const input = card.querySelector('[data-field="' + key + '"]');
      const row = input ? input.closest("[data-detail]") : null;
      if (!input || (row && row.style.display === "none")) return;
      payload[key] = input.value;
    });
    out.push(normalizeDetectionItem(payload));
  }
  return out;
}

// 卡片是否正对着当前节点、并且这一块是展开的。藏着或还是上一块的 DOM 时，禁止读回。
function cardsAreLive(kind) {
  const n = findNode(selectedNodeId);
  if (!n || cardPanelNodeId !== n.node_id) return false;
  const rule = sectionRuleFor(n);
  return kind === "exec" ? !!rule.exec : !!rule.det;
}

// 卡片列表 → 节点模型（doSync=false 时只更内存，不触发后端同步）
function syncItemsFromCards(kind, doSync) {
  const n = findNode(selectedNodeId);
  if (!n || !cardsAreLive(kind)) return;
  if (kind === "exec") {
    n.executors = keepHiddenList(true, collectExecutors(n.executors || []), n.executors);
  } else {
    n.detections = keepHiddenList(true, collectDetections(n.detections || []), n.detections);
    if (sectionVisible("motion", n)) refreshMotionCards(n);
  }
  if (doSync !== false) debouncedSync(n.node_id);
}

// 类型下拉变了：就地切「自定义」框显隐、按新类型重算参数区，然后同步。
//
// 为什么**不整卡重建**：选了「其他（自定义）」时，数据里存的 type 是空串
// （名字在自由文本框里），重建会把下拉回填成「（未选择）」，用户刚选的那一项当场跳掉。
// 重建只在切节点 / 器件库变动时做（见 refreshSignalSections）。
function onCardTypeChanged(kind, card) {
  const n = findNode(selectedNodeId);
  if (!n || !card || !cardsAreLive(kind)) return;

  const isCustom = typeSelIsCustom(card);
  const customInp = card.querySelector('[data-field="type_custom"]');
  const customWrap = customInp
    ? (customInp.closest(".dev-field") || customInp.parentElement)
    : null;
  if (customWrap) customWrap.style.display = isCustom ? "block" : "none";
  if (isCustom && customInp) customInp.value = "";   // 新选「自定义」→ 从空开始填

  if (kind === "exec") {
    const idx = Number(card.getAttribute("data-index"));
    n.executors = collectExecutors(n.executors || []);
    const item = n.executors[idx];
    if (item) {
      const oldFields = card.querySelector('[data-role="custom-fields"]');
      const nextFields = buildCustomValueFields("exec", item);
      if (oldFields && oldFields.parentNode) oldFields.parentNode.replaceChild(nextFields, oldFields);
      const box = card.querySelector("[data-io]");
      if (box) fillIoBox(box, card, item);
      applyExecCardRules(card);
    }
  } else {
    const idx = Number(card.getAttribute("data-index"));
    applyDetectionDetails(card, currentDetectTypeOfCard(card, ""));
    n.detections = collectDetections(n.detections || []);
    const item = n.detections[idx];
    if (item) {
      const oldFields = card.querySelector('[data-role="custom-fields"]');
      const nextFields = buildCustomValueFields("detect", item);
      if (oldFields && oldFields.parentNode) oldFields.parentNode.replaceChild(nextFields, oldFields);
    }
    applyDetectionDetails(card, currentDetectTypeOfCard(card, item ? item.type : ""));
  }
  if (kind === "exec") {
    refreshMotionSection();
    alignLinkedExecutorTypes().forEach(function (id) {
      if (id !== n.node_id) syncNodeAll(id);
    });
  }
  debouncedSync(n.node_id);
}

function onAddCard(kind) {
  const n = findNode(selectedNodeId);
  if (!n || !cardsAreLive(kind)) return;
  if (kind === "exec") {
    const arr = collectExecutors(n.executors || []);
    arr.push(normalizeExecutorItem({}));
    n.executors = arr;
  } else {
    const arr = collectDetections(n.detections || []);
    arr.push(normalizeDetectionItem({}));
    n.detections = arr;
  }
  renderDeviceCards(kind);
  refreshSignalSections();   // 列表非空 → 该区一定显示
  debouncedSync(n.node_id);
  setStatus(kind === "exec" ? "已添加第 " + n.executors.length + " 个动作" : "已添加第 " + n.detections.length + " 条反馈");
}

function onRemoveCard(kind, index) {
  const n = findNode(selectedNodeId);
  if (!n || !cardsAreLive(kind)) return;
  const arr = kind === "exec" ? collectExecutors(n.executors || []) : collectDetections(n.detections || []);
  if (index < 0 || index >= arr.length) return;
  arr.splice(index, 1);
  if (kind === "exec") n.executors = arr; else n.detections = arr;
  renderDeviceCards(kind);
  refreshSignalSections();
  debouncedSync(n.node_id);
  setStatus((kind === "exec" ? "已删除动作 #" : "已删除反馈 #") + (index + 1) + "（剩余 " + arr.length + " 项）");
}

// ---------------------------------------------------------------- 自定义类型登记（批次 A 逻辑，改为按卡片）

function loadStoredTypes(key) {
  try {
    const raw = window.localStorage.getItem(key);
    const arr = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(arr)) return [];
    return arr.filter(function (s) { return typeof s === "string" && s.trim(); });
  } catch (err) {
    return [];   // 隐私模式 / 数据损坏 → 当作没登记过
  }
}

function saveStoredTypes(key, arr) {
  try {
    window.localStorage.setItem(key, JSON.stringify(arr));
  } catch (err) {
    /* 存不下就算了，不影响主流程 */
  }
}

// 把已登记的名称插到「其他（自定义）」之前；重复调用不会产生重复项
function applyStoredTypes(selectEl, key) {
  if (!selectEl) return;

  const stale = selectEl.querySelectorAll('option[data-stored="1"]');
  for (let i = 0; i < stale.length; i++) stale[i].parentNode.removeChild(stale[i]);

  let sentinel = null;
  const builtin = {};
  for (let i = 0; i < selectEl.options.length; i++) {
    const opt = selectEl.options[i];
    builtin[opt.value] = true;
    if (opt.value === CUSTOM_TYPE_VALUE) sentinel = opt;
  }

  loadStoredTypes(key).forEach(function (name) {
    if (builtin[name]) return;      // 与内置具名类型重名 → 跳过
    builtin[name] = true;
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    opt.setAttribute("data-stored", "1");
    if (sentinel) selectEl.insertBefore(opt, sentinel);
    else selectEl.appendChild(opt);
  });
}

// 启动时把已登记的自定义类型同步到卡片下拉（批次 A：phase3-update2-001）
// 卡片下拉在 typeField() 建卡时已各自 applyStoredTypes()；这里兜底同步一次已渲染的卡片。
// 注意：applyStoredTypes 会先删掉旧的 data-stored 选项，若正好选着被删的那个，value 会被清空 ——
// 所以先记住当前值、同步完再回填。
function refreshTypeSelects() {
  [["exec", STORE_KEY_EXEC_TYPES], ["detect", STORE_KEY_DETECT_TYPES]].forEach(function (pair) {
    const listEl = cardListEl(pair[0]);
    if (!listEl) return;
    const sels = listEl.querySelectorAll('[data-field="type"]');
    for (let i = 0; i < sels.length; i++) {
      const keep = sels[i].value;
      applyStoredTypes(sels[i], pair[1]);
      setSelectValue(sels[i], keep);
    }
  });
}

// 点「＋」：把自定义框里的名称登记为常驻候选
function registerCustomType(kind, card) {
  if (!card) return;
  const sel = card.querySelector('[data-field="type"]');
  const custom = card.querySelector('[data-field="type_custom"]');
  const storeKey = kind === "exec" ? STORE_KEY_EXEC_TYPES : STORE_KEY_DETECT_TYPES;
  const name = custom ? asStr(custom.value).trim() : "";
  if (!name) {
    setStatus("请先在「自定义类型」框里输入名称，再点 ＋ 登记");
    return;
  }

  const existed = selectHasValue(sel, name);
  if (!existed) {
    const arr = loadStoredTypes(storeKey);
    if (arr.indexOf(name) < 0) { arr.push(name); saveStoredTypes(storeKey, arr); }
  }

  // 先把自由文本框里的名称收进模型，再重绘 —— 重绘后它就是常规候选了
  syncItemsFromCards(kind, false);
  renderDeviceCards(kind);
  const n = findNode(selectedNodeId);
  if (n) debouncedSync(n.node_id);
  setStatus(existed ? "「" + name + "」已在下拉中，已为你选中" : "已登记「" + name + "」，下次可直接选择");
}

// ---------------------------------------------------------------- 器件库（/api/devices）

let devices = [];              // 器件库内存副本
let deviceToken = 0;           // 版本号：变了就让属性面板里的卡片重建
let typeLibrary = { executors: [], detections: [] };
let typeLibraryToken = 0;
const deviceSaveTimers = {};
let devicePanelOpen = false;
// 与列表重建同一类问题：renderDevicePanel() 会 innerHTML="" 清空列表，
// 被拆掉的输入框在失焦时会抛一次 change —— 若被委托监听接住，就会把「重建前」的旧值写回器件。
// 用闸门把重建期间的噪声挡掉（同 batch B 的 listRendering）。
let deviceRendering = false;

function normalizeDevice(raw) {
  const r = asPlainDict(raw);
  return {
    device_id: asStr(r.device_id),
    category: (r.category === "system") ? "system" : "field",
    name: asStr(r.name),
    type: asStr(r.type),
    model: asStr(r.model),
    quantity: (typeof r.quantity === "number" && r.quantity >= 1) ? r.quantity : 1,
    parameters: asPlainDict(r.parameters),
    control_mode: asStr(r.control_mode),
    signal_alias: asStr(r.signal_alias),
    signal_type: asStr(r.signal_type),
    notes: asStr(r.notes)
  };
}

function deviceById(id) {
  if (!id) return null;
  for (let i = 0; i < devices.length; i++) {
    if (devices[i].device_id === id) return devices[i];
  }
  return null;
}

async function loadTypeLibrary(opts) {
  if (typeof fetch !== "function") return;
  try {
    const res = await fetch("/api/type-library", { cache: "no-store" });
    if (!res.ok) return;
    const data = await res.json();
    typeLibrary = {
      executors: Array.isArray(data.executors) ? data.executors : [],
      detections: Array.isArray(data.detections) ? data.detections : []
    };
    typeLibraryToken += 1;
    if ((!opts || opts.refresh !== false) && selectedNodeId !== null && selectedNodeId !== undefined) {
      cardPanelTypeToken = -1;
      refreshSignalSections();
    }
  } catch (err) {
    /* 类型库读不到时按空库，不打断编辑 */
  }
}

async function saveNewLibraryType(kind, card) {
  if (!card || typeof fetch !== "function") return;
  const name = cardFieldValue(card, "new_type_name").trim();
  if (!name) {
    setStatus("请先填类型名称");
    return;
  }
  const fields = [];
  card.querySelectorAll("[data-new-field]").forEach(function (row) {
    const labelEl = row.querySelector("[data-new-label]");
    const kindEl = row.querySelector("[data-new-kind]");
    const optEl = row.querySelector("[data-new-options]");
    const label = labelEl ? asStr(labelEl.value).trim() : "";
    if (!label) return;
    const fieldKind = kindEl ? kindEl.value : "text";
    const field = { label: label, kind: fieldKind };
    if (fieldKind === "select") {
      field.options = asStr(optEl ? optEl.value : "").split(/[,，]/).map(function (part) { return part.trim(); }).filter(Boolean);
    }
    fields.push(field);
  });
  const body = { name: name, fields: fields };
  if (kind === "exec") {
    const di = Number(cardFieldValue(card, "new_type_di"));
    const dout = Number(cardFieldValue(card, "new_type_do"));
    body.di = isFinite(di) && di >= 0 ? Math.round(di) : 0;
    body.do = isFinite(dout) && dout >= 0 ? Math.round(dout) : 1;
  }
  try {
    const res = await fetch("/api/type-library/" + (kind === "exec" ? "executors" : "detections"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
    if (!res.ok) {
      setStatus("类型没有保存。选项字段要至少写一个选项。");
      return;
    }
    const saved = await res.json();
    await loadTypeLibrary({ refresh: false });
    const n = findNode(selectedNodeId);
    if (!n) return;
    const idx = Number(card.getAttribute("data-index"));
    const list = kind === "exec" ? n.executors : n.detections;
    if (list && list[idx]) {
      list[idx].type = "custom:" + saved.id;
      if (kind === "exec") {
        const spec = Object.assign({}, list[idx].spec || {});
        spec.custom_di = saved.di;
        spec.custom_do = saved.do;
        spec.type_name = saved.name;
        list[idx].spec = spec;
      }
    }
    cardPanelNodeId = null;
    refreshSignalSections();
    debouncedSync(n.node_id);
    setStatus("已新增类型「" + saved.name + "」");
  } catch (err) {
    setStatus("类型没有保存：" + err.message);
  }
}

async function loadDevices() {
  try {
    const res = await fetch("/api/devices", { cache: "no-store" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const list = await res.json();
    devices = (Array.isArray(list) ? list : []).map(normalizeDevice);
    deviceToken += 1;
  } catch (err) {
    devices = [];
    setStatus("器件库加载失败：" + err.message);
  }
  if (devicePanelOpen) renderDevicePanel();
}

function renderDevicePanel() {
  const listEl = el("device-list");
  if (!listEl) return;
  deviceRendering = true;
  try {
    listEl.innerHTML = "";

    if (!devices.length) {
      const p = document.createElement("p");
      p.className = "device-empty";
      p.textContent = "器件库还是空的。点右上角「+ 新增器件」，先登记常用器件（气缸、磁性开关、HMI…），之后各步骤直接引用。";
      listEl.appendChild(p);
      return;
    }

    DEVICE_CATEGORY_OPTIONS.forEach(function (pair) {
      const cat = pair[0];
      const group = devices.filter(function (d) { return d.category === cat; });
      if (!group.length) return;

      const head = document.createElement("div");
      head.className = "device-group-title";
      head.textContent = pair[1] + "　（" + group.length + " 条）";
      listEl.appendChild(head);

      group.forEach(function (d) { listEl.appendChild(buildDeviceCard(d)); });
    });
  } finally {
    deviceRendering = false;
  }
}

function deviceTextCell(labelText, field, value, placeholder, narrow) {
  const cell = document.createElement("div");
  cell.className = "device-cell" + (narrow ? " narrow" : "");
  const lb = document.createElement("label");
  lb.textContent = labelText;
  const inp = document.createElement("input");
  inp.type = "text";
  inp.setAttribute("data-field", field);
  inp.placeholder = placeholder || "";
  inp.value = value === undefined || value === null ? "" : value;
  cell.appendChild(lb);
  cell.appendChild(inp);
  return cell;
}

function buildDeviceCard(dev) {
  const card = document.createElement("div");
  card.className = "device-card";
  card.setAttribute("data-device-id", dev.device_id);

  const head = document.createElement("div");
  head.className = "device-card-head";
  const idTag = document.createElement("span");
  idTag.className = "device-id-tag";
  idTag.textContent = dev.device_id;
  const del = document.createElement("button");
  del.type = "button";
  del.className = "device-del";
  del.textContent = "删除";
  del.setAttribute("data-del-device", dev.device_id);
  head.appendChild(idTag);

  const catCell = document.createElement("div");
  catCell.className = "device-cell narrow";
  const catLabel = document.createElement("label");
  catLabel.textContent = "类别";
  const catSel = document.createElement("select");
  catSel.setAttribute("data-field", "category");
  fillSelect(catSel, DEVICE_CATEGORY_OPTIONS, dev.category);
  catCell.appendChild(catLabel);
  catCell.appendChild(catSel);
  head.appendChild(catCell);
  head.appendChild(del);
  card.appendChild(head);

  const row1 = document.createElement("div");
  row1.className = "device-row";
  row1.appendChild(deviceTextCell("名称", "name", dev.name, "如 取袋气缸"));
  row1.appendChild(deviceTextCell("类型", "type", dev.type, "如 cylinder / HMI / 温控表"));
  row1.appendChild(deviceTextCell("型号", "model", dev.model, "如 CXSP20A-15"));
  card.appendChild(row1);

  const row2 = document.createElement("div");
  row2.className = "device-row";
  row2.appendChild(deviceTextCell("数量", "quantity", dev.quantity, "", true));
  row2.appendChild(deviceTextCell("控制模式", "control_mode", dev.control_mode, "如 单电控"));
  row2.appendChild(deviceTextCell("信号别名", "signal_alias", dev.signal_alias, "如 DS-B-下降"));
  const sigCell = document.createElement("div");
  sigCell.className = "device-cell narrow";
  const sigLabel = document.createElement("label");
  sigLabel.textContent = "信号类型";
  const sigSel = document.createElement("select");
  sigSel.setAttribute("data-field", "signal_type");
  fillSelect(sigSel, DETECTION_SIGNAL_TYPE_OPTIONS, dev.signal_type);
  sigCell.appendChild(sigLabel);
  sigCell.appendChild(sigSel);
  row2.appendChild(sigCell);
  row2.appendChild(deviceTextCell("备注", "notes", dev.notes, ""));
  card.appendChild(row2);

  return card;
}

async function openDevicePanel() {
  const panel = el("device-panel");
  if (!panel) return;
  devicePanelOpen = true;
  panel.style.display = "flex";
  await loadDevices();
  setStatus("器件库：共 " + devices.length + " 条");
}

function closeDevicePanel() {
  const panel = el("device-panel");
  if (panel) panel.style.display = "none";
  devicePanelOpen = false;
}

function isDevicePanelOpen() {
  const panel = el("device-panel");
  return !!(panel && panel.style.display === "flex");
}

// 顶部「+ 新增器件」（index.html 内联 onclick 调用）
async function addDevice() {
  try {
    const res = await fetch("/api/devices", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ category: "field", name: "新器件", type: "", model: "", quantity: 1 })
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const dev = normalizeDevice(await res.json());
    devices.push(dev);
    deviceToken += 1;
    renderDevicePanel();
    refreshSignalSections();
    setStatus("已新增器件 " + dev.device_id + "，请填写名称、类型与型号");
  } catch (err) {
    setStatus("新增器件失败：" + err.message);
  }
}

function onDeviceFieldChanged(evt) {
  const target = evt.target;
  if (!target || !target.getAttribute) return;
  if (deviceRendering) return;                                          // 列表正在重建 → 旧 DOM 的噪声
  if (target.isConnected === false) return;                             // 已被拆掉的输入框，双保险
  const card = target.closest ? target.closest(".device-card") : null;
  if (!card) return;
  const dev = deviceById(card.getAttribute("data-device-id"));
  if (!dev) return;
  const field = target.getAttribute("data-field");
  if (!field || field === "device_id") return;

  if (field === "quantity") {
    const v = parseInt(target.value, 10);
    dev.quantity = (isNaN(v) || v < 1) ? 1 : v;
  } else {
    dev[field] = asStr(target.value);
  }

  if (field === "category") renderDevicePanel();   // 分组变了 → 重排
  deviceToken += 1;
  refreshSignalSections();                          // 卡片上的器件摘要要跟着变
  debouncedDeviceSave(dev.device_id);
}

async function saveDevice(deviceId) {
  const dev = deviceById(deviceId);
  if (!dev) return;
  try {
    const res = await fetch("/api/devices/" + encodeURIComponent(deviceId), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        category: dev.category, name: dev.name, type: dev.type, model: dev.model,
        quantity: dev.quantity, parameters: dev.parameters, control_mode: dev.control_mode,
        signal_alias: dev.signal_alias, signal_type: dev.signal_type, notes: dev.notes
      })
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const saved = normalizeDevice(await res.json());
    for (let i = 0; i < devices.length; i++) {
      if (devices[i].device_id === deviceId) devices[i] = saved;
    }
    deviceToken += 1;
    refreshSignalSections();
    // 把改动推给引用它的节点，避免节点里的镜像快照过期
    await pushDeviceToNodes(deviceId);
    setStatus("器件 " + deviceId + " 已保存");
  } catch (err) {
    setStatus("器件保存失败：" + err.message);
  }
}

function debouncedDeviceSave(deviceId) {
  clearTimeout(deviceSaveTimers[deviceId]);
  deviceSaveTimers[deviceId] = setTimeout(function () { saveDevice(deviceId); }, 500);
}

// 器件改了 → 把引用它的节点按器件库重新解析并回写（节点侧是镜像快照，不能让它过期）
async function pushDeviceToNodes(deviceId) {
  const dev = deviceById(deviceId);
  if (!dev) return;
  let touched = 0;
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i];
    let hit = false;
    (n.executors || []).forEach(function (e) {
      if (e.device_id !== deviceId) return;
      e.type = dev.type; e.model = dev.model;
      e.parameters = clonePlain(dev.parameters); e.control_mode = dev.control_mode;
      if (e.type !== "servo" && e.type !== "electric_actuator") delete e.io_config;
      hit = true;
    });
    (n.detections || []).forEach(function (d) {
      if (d.device_id !== deviceId) return;
      d.type = dev.type; d.part_model = dev.model;
      d.signal_alias = dev.signal_alias; d.signal_type = dev.signal_type;
      hit = true;
    });
    if (!hit) continue;
    touched += 1;
    try {
      await fetch("/api/nodes/" + n.node_id, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ executors: n.executors, detections: n.detections })
      });
    } catch (err) {
      /* 尽力而为，不阻断器件保存 */
    }
  }
  if (touched) setStatus("器件 " + deviceId + " 的参数已同步到 " + touched + " 个引用它的节点");
}

// 删除器件：清掉节点里的悬空引用（保留镜像值），再刷新
async function deleteDevice(deviceId) {
  const dev = deviceById(deviceId);
  try {
    const res = await fetch("/api/devices/" + encodeURIComponent(deviceId), { method: "DELETE" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    devices = devices.filter(function (d) { return d.device_id !== deviceId; });
    deviceToken += 1;
    await clearDeviceRefs(deviceId);
    renderDevicePanel();
    cardPanelToken = -1;   // 强制重建卡片（引用状态变了）
    refreshSignalSections();
    setStatus("已删除器件 " + deviceId + (dev && dev.name ? "（" + dev.name + "）" : "") +
      "；引用它的节点已解除引用，参数值保留");
  } catch (err) {
    setStatus("删除器件失败：" + err.message);
  }
}

async function clearDeviceRefs(deviceId) {
  for (let i = 0; i < nodes.length; i++) {
    const n = nodes[i];
    let hit = false;
    (n.executors || []).forEach(function (e) {
      if (e.device_id === deviceId) { e.device_id = ""; hit = true; }
    });
    (n.detections || []).forEach(function (d) {
      if (d.device_id === deviceId) { d.device_id = ""; hit = true; }
    });
    if (!hit) continue;
    try {
      await fetch("/api/nodes/" + n.node_id, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ executors: n.executors, detections: n.detections })
      });
    } catch (err) {
      /* 尽力而为 */
    }
  }
}

// ---------------------------------------------------------------- 一次性事件绑定

// 与 bindFlowBindings 同一套路：回填（refresh*/render*）与监听注册分开，
// 否则每次 render() 都会往同一批 DOM 上再挂一遍监听，PUT 会被重复触发
// phase3-update2-004：切换 function 时，若新角色不再承载某侧内容而该侧已有数据，
// 弹二次确认后再清空 —— 用户点「取消」则整个切换一起撤销（下拉也回滚）。
// 硬约束：任何情况下都不允许静默丢数据（批次 A 要求「隐藏 ≠ 清空」）。
function applyFunctionChange(n, nextFn) {
  const prevFn = n.function;
  if (nextFn === prevFn) return true;

  const rule = FUNCTION_SECTION_RULES[nextFn] || FUNCTION_SECTION_RULES.other;
  const dropExec = !rule.exec && hasExecData(n);
  const dropDet = !rule.detect && hasDetectData(n);

  if (dropExec || dropDet) {
    const parts = [];
    if (dropExec) parts.push((n.executors || []).length + " 个动作");
    if (dropDet) parts.push((n.detections || []).length + " 条反馈");

    // 角色中文名直接取下拉选项文本，不另建一份映射（避免两处不同步）
    const funcSel = el("prop-function");
    let roleName = nextFn;
    if (funcSel) {
      for (let i = 0; i < funcSel.options.length; i++) {
        if (funcSel.options[i].value === nextFn) { roleName = funcSel.options[i].text; break; }
      }
    }
    const msg = "把信号角色改为「" + roleName + "」后，这个节点不再承载：\n\n" +
      "　· " + parts.join("\n　· ") + "\n\n" +
      "这些内容会一并清空且无法撤销。确定继续吗？\n" +
      "（点「取消」将保持原角色与原数据）";

    if (!window.confirm(msg)) return false;   // 用户反悔 → 整个切换都不生效
    if (dropExec) n.executors = [];
    if (dropDet) n.detections = [];
  }

  n.function = nextFn;

  // v1.6：切到「报警提示（无 DO）」且还没写报警内容 → 用节点名兜底预填。
  // 目的：让「标了角色」这一步就等于「这条报警已登记」——候选池立刻有它，
  // 而且由同一块复制出来的副本天然同名 → 不用任何额外操作就是同一条报警。
  // 只做预填，用户随时可改；已有内容时一律不动（绝不覆盖用户填过的东西）。
  if (nextFn === "alarm_notice") {
    const f = ensureFlow(n);
    if (!String(f.alarm_tag || "").trim()) f.alarm_tag = (n.name || "").trim();
  }

  return true;
}

function bindSignalFields() {
  const funcEl = el("prop-function");
  if (funcEl) funcEl.addEventListener("change", function () {
    const n = findNode(selectedNodeId);
    if (!n) return;
    if (!applyFunctionChange(n, funcEl.value || "other")) {
      funcEl.value = n.function || "other";   // 取消 → 下拉回滚，避免"界面变了但没生效"
      return;
    }
    // 角色一旦离开「执行动作（DO）」，「同一台设备」这个前提就不成立了。
    // 这里静默摘掉关联指针 —— 它是引用而不是用户手打的内容，摘掉不涉及丢录入，
    // 所以不套 applyFunctionChange 那套「丢数据必须确认」的约束。
    let clearedRel = false;
    if ((n.function || "other") !== "actuator_output") {
      const f = ensureFlow(n);
      if (f.related_action_id !== null && f.related_action_id !== undefined) {
        const ref = findNode(f.related_action_id);
        const keepHeater = firstExecType(ref) === "heater" && (n.type === "decision" || n.function === "status_feedback");
        if (!keepHeater) {
          f.related_action_id = null;
          clearedRel = true;
          showToast("已经不是「执行动作」，和前面那一步的关联去掉了。", "info");
        }
      }
    }
    refreshSignalSections();   // 角色变了 → 重算显示哪些录入区 + 刷新 DO/DI 标识
    // 同时改了 function 和 flow（清关联 / v1.6 预填报警内容）→ 必须合并成一次 PUT。
    // ⚠️ debouncedSync 的载荷**不含 flow**（只有 name/type/notes/function/executors/detections），
    // 只有 syncNodeAll 才带 flow —— 切到「报警提示」会顺带写 flow.alarm_tag，
    // 走错同步函数就会「界面看着有值、存盘其实是空」。
    const touchedFlow = clearedRel || (n.function || "other") === "alarm_notice";
    if (touchedFlow) syncNodeAll(n.node_id); else debouncedSync(n.node_id);
  });

  // 执行机构 / 检测元件：列表用事件委托，重建 DOM 后不需要重新挂监听
  ["exec", "detect"].forEach(function (kind) {
    const listEl = cardListEl(kind);
    if (!listEl) return;

    function handler(evt) {
      if (listRendering[kind]) return;   // 列表正在重建 → 这是被拆掉的旧 DOM 发出的噪声
      if (evt && evt.target && evt.target.isConnected === false) return;   // 双保险
      const target = evt.target;
      const field = target && target.getAttribute ? target.getAttribute("data-field") : null;

      if (field === "type") { onCardTypeChanged(kind, target.closest(".dev-card")); return; }
      const card = target.closest ? target.closest(".dev-card") : null;
      if (card && (field === "cylinder_extend" || field === "cylinder_retract")) {
        const n = findNode(selectedNodeId);
        if (!n || !cardsAreLive("exec")) return;
        n.executors = collectExecutors(n.executors || []);
        const end = field === "cylinder_extend" ? "extend" : "retract";
        const touched = toggleCylinderEnd(n, end, !!target.checked);
        if (sectionVisible("detect", n)) renderDeviceCards("detect");
        if (!target.checked && cylinderEndPresent(n, end)) {
          target.checked = true;
          const labels = cylinderEndLabels(componentCylinder(n));
          setStatus("这一步已经有手填的" + (labels[end] || "") + "到位检测，没有再删。要去掉请删除那条反馈。");
        }
        debouncedSync(n.node_id);
        touched.forEach(function (id) { if (id !== n.node_id) debouncedSync(id); });
        return;
      }
      if (card && target && target.getAttribute && (target.getAttribute("data-spec") === "end_a_name" || target.getAttribute("data-spec") === "end_b_name")) {
        refreshCylinderEndCaptions(card);
      }
      if (card && target && target.getAttribute && target.getAttribute("data-spec") === "actuator_mode") {
        const box = card.querySelector("[data-io]");
        if (box) {
          box.setAttribute("data-io-touched", "1");
          const mode = target.value || "legacy";
          applyIoVisibility(box, mode === "" ? "legacy" : mode);
          refreshIoSum(card);
        }
      }
      if (target && target.getAttribute && target.getAttribute("data-new-kind")) {
        const row = target.closest("[data-new-field]");
        const opt = row ? row.querySelector("[data-new-options]") : null;
        if (opt) opt.style.display = target.value === "select" ? "" : "none";
        return;
      }
      if (card && (field === "control_bus" || (field && field.indexOf("io_") === 0))) {
        const box = card.querySelector("[data-io]");
        if (box) box.setAttribute("data-io-touched", "1");
        if (field === "control_bus") {
          applyIoVisibility(box, target.value);
          clearHiddenIoChecks(box);
        }
        refreshIoSum(card);
      }
      syncItemsFromCards(kind);
    }

    listEl.addEventListener("input", handler);
    listEl.addEventListener("change", handler);
    listEl.addEventListener("click", function (evt) {
      const addField = evt.target.closest ? evt.target.closest("[data-add-type-field]") : null;
      if (addField) {
        evt.preventDefault();
        const form = addField.closest('[data-role="new-type"]');
        const host = form ? form.querySelector("[data-new-fields]") : null;
        if (host) host.appendChild(newTypeFieldRow());
        return;
      }
      const saveType = evt.target.closest ? evt.target.closest("[data-save-type]") : null;
      if (saveType) {
        evt.preventDefault();
        saveNewLibraryType(saveType.getAttribute("data-save-type"), saveType.closest(".dev-card"));
        return;
      }
      const reg = evt.target.closest ? evt.target.closest(".btn-register-type") : null;
      if (reg) {
        evt.preventDefault();
        registerCustomType(reg.getAttribute("data-register"), reg.closest(".dev-card"));
        return;
      }
      const del = evt.target.closest ? evt.target.closest(".dev-card-del") : null;
      if (del) {
        evt.preventDefault();
        const idx = Number(del.getAttribute("data-del-index"));
        if (!isNaN(idx)) onRemoveCard(del.getAttribute("data-del-kind"), idx);
      }
    });
    // 面板内按钮默认会抢焦点；统一下压，避免打断输入
    listEl.addEventListener("mousedown", function (evt) {
      if (evt.target.closest && evt.target.closest("button")) evt.preventDefault();
    });
  });

  const addExec = el("btn-add-executor");
  if (addExec) addExec.addEventListener("click", function (evt) { evt.preventDefault(); onAddCard("exec"); });
  const addDet = el("btn-add-detection");
  if (addDet) addDet.addEventListener("click", function (evt) { evt.preventDefault(); onAddCard("detect"); });

  const motionList = el("motion-list");
  if (motionList) {
    motionList.addEventListener("input", onMotionField);
    motionList.addEventListener("change", onMotionField);
  }
}

// 器件库面板：列表同样用事件委托
function bindDeviceLibrary() {
  const panel = el("device-panel");
  if (panel) {
    panel.addEventListener("mousedown", function (evt) {
      if (evt.target === panel) closeDevicePanel();
    });
  }
  const listEl = el("device-list");
  if (!listEl) return;

  listEl.addEventListener("input", onDeviceFieldChanged);
  listEl.addEventListener("change", onDeviceFieldChanged);
  listEl.addEventListener("click", function (evt) {
    const del = evt.target.closest ? evt.target.closest(".device-del") : null;
    if (!del) return;
    evt.preventDefault();
    const id = del.getAttribute("data-del-device");
    if (id) deleteDevice(id);
  });
  listEl.addEventListener("mousedown", function (evt) {
    if (evt.target.closest && evt.target.closest("button")) evt.preventDefault();
  });
}

// ====== 设备基础信息区（phase3-update）======
// 落点：data/project.json 的 project 对象（/api/project 的 GET/PUT）

let projectSaveTimer = null;

function projectPayload() {
  return {
    project: {
      name: inputValue("proj-name"),
      equipment_name: inputValue("proj-equipment"),
      description: inputValue("proj-desc", false)
    }
  };
}

async function loadProjectInfo() {
  try {
    const res = await fetch("/api/project", { cache: "no-store" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const data = await res.json();
    const p = (data && typeof data.project === "object" && data.project) ? data.project : {};
    const nameEl = el("proj-name");
    const eqEl = el("proj-equipment");
    const descEl = el("proj-desc");
    if (nameEl) nameEl.value = p.name || "";
    if (eqEl) eqEl.value = p.equipment_name || "";
    if (descEl) descEl.value = p.description || "";
  } catch (err) {
    setStatus("项目信息加载失败：" + err.message);
  }
}

// 「保存项目」按钮（index.html 内联 onclick 调用）；
// 输入时自动保存传 { silent: true }，成功不刷状态栏，失败才提示
async function saveProject(opts) {
  try {
    const res = await fetch("/api/project", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(projectPayload())
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    await res.json();
    if (!opts || opts.silent !== true) setStatus("项目信息已保存");
    return true;
  } catch (err) {
    setStatus("项目信息保存失败：" + err.message);
    return false;
  }
}

function debouncedSaveProject() {
  clearTimeout(projectSaveTimer);
  projectSaveTimer = setTimeout(function () { saveProject({ silent: true }); }, 800);
}

function bindProjectInfo() {
  ["proj-name", "proj-equipment", "proj-desc"].forEach(function (id) {
    const e = el(id);
    if (e) e.addEventListener("input", debouncedSaveProject);
  });
}

// ====== 事件绑定 ======
function bindToolbar() {
  document.querySelectorAll(".tool-item").forEach(function (item) {
    item.addEventListener("mousedown", function (evt) {
      evt.preventDefault();
      dragState = { kind: "create", type: item.getAttribute("data-type") };
      setStatus("拖到画布上放置「" + item.textContent.trim() + "」节点");
    });
  });
}

function bindConnectPopup() {
  const popup = document.getElementById("conn-type-popup");
  if (!popup) return;
  const okBtn = document.getElementById("conn-type-success");
  const failBtn = document.getElementById("conn-type-fail");
  // phase3-update2-006：改绑 mousedown。弹窗在"松开鼠标之前"就已弹出，
  // 用户手势是「按住节点 → 滑到按钮 → 松手」，此时 click 会被派发给 body 而非按钮，
  // 绑 mousedown 才能接住这种手势（也兼容先松开再点按钮）。
  if (okBtn) okBtn.addEventListener("mousedown", function (evt) { evt.preventDefault(); evt.stopPropagation(); chooseConnectionType("on_success"); });
  if (failBtn) failBtn.addEventListener("mousedown", function (evt) { evt.preventDefault(); evt.stopPropagation(); chooseConnectionType("on_fail"); });
}

// 把键盘焦点从属性面板的输入控件上移开（点画布时调用）。
//
// phase3-update2-018 修：下面几个分支都调了 evt.preventDefault()（防止拖拽变成选文字），
// 而 preventDefault 会**阻止焦点转移** —— 用户上一笔刚在面板输入框里打过字，
// 再来点画布上的线/节点，焦点仍停在那个 input 上；
// 而 bindKeyboard() 开头就是「焦点在 input/textarea/select → 直接 return」，
// 于是 Delete（删线 / 删节点）、Ctrl+D（复制）**全部被无声吞掉**。
// 出线列表还在时，删线有列表里的按钮兜底，所以没人发现；
// 列表移除后画布删线成了唯一入口，必须先修这个。
function blurPanelInput() {
  const a = document.activeElement;
  if (!a) return;
  const tag = (a.tagName || "").toLowerCase();
  if ((tag === "input" || tag === "textarea" || tag === "select") && a.blur) a.blur();
}

function bindCanvas() {
  const svg = document.getElementById("main-svg");

  svg.addEventListener("mousedown", function (evt) {
    if (dragState && dragState.kind === "create") return; // 由 mouseup 落地创建

    // 0) 中键（滚轮按下）= 抓着画布拖视野。
    //    放在所有分支之前：按在节点/线上也一样是平移，不会误选中。
    //    左键正拖着线时也照常生效 —— 那种时候左键腾不出来，中键正好把远处目标拖进视野。
    if (evt.button === 1) {
      evt.preventDefault();
      evt.stopPropagation();
      middlePan = {
        startX: evt.clientX,
        startY: evt.clientY,
        panX: panX,
        panY: panY
      };
      svg.classList.add("panning");
      return;
    }

    blurPanelInput();   // 点画布 = 操作对象切回画布（见上）

    // 1) 按住节点右侧 "+" 手柄 → 开始拖拽拉线（phase3-update2-006）
    const handleEl = evt.target.closest ? evt.target.closest(".connect-handle") : null;
    if (handleEl) {
      evt.stopPropagation();
      beginDragConnection(Number(handleEl.getAttribute("data-node-id")), evt);
      evt.preventDefault();
      return;
    }

    // 2) 点已有连线 → 选中该连线
    const connEl = evt.target.closest ? evt.target.closest(".connection") : null;
    if (connEl && !connectionMode && !dragConn) {
      selectConnection(
        Number(connEl.getAttribute("data-source-id")),
        connEl.getAttribute("data-action-type"),
        Number(connEl.getAttribute("data-target-id"))
      );
      evt.preventDefault();
      return;
    }

    const nodeEl = evt.target.closest ? evt.target.closest(".node") : null;
    if (nodeEl) {
      const id = Number(nodeEl.getAttribute("data-node-id"));
      // 3) 连线模式下点节点 → 弹「成功路径 / 失败路径」（属性面板按钮的备选路径）
      if (connectionMode) {
        if (id === connectionSourceId) {
          setStatus("不能连接到自身，请选择其他节点");
          return;
        }
        const srcNode = findNode(connectionSourceId);
        if (srcNode && srcNode.type === "branch") {
          const sourceId = connectionSourceId;
          const targetId = id;
          exitConnectionMode(null);
          addParallelTarget(sourceId, targetId);
          evt.preventDefault();
          return;
        }
        pendingTargetId = id;
        showTypePopup(evt.clientX, evt.clientY);
        setStatus("请选择连线类型：#" + connectionSourceId + " → #" + id);
        evt.preventDefault();
        return;
      }
      const n = findNode(id);
      if (!n) return;
      selectNode(id);
      const p = svgPoint(evt);
      dragState = {
        kind: "move",
        nodeId: id,
        offsetX: p.x - n.x,
        offsetY: p.y - n.y,
        moved: false
      };
      evt.preventDefault();
    } else {
      // 4) 点空白 → 若在连线模式则退出（正确消错），并取消选中
      if (connectionMode) {
        exitConnectionMode("已取消连线");
      } else {
        clearConnectionSelection(false);
      }
      selectNode(null);

      // phase3-update2-007：按住空白拖动 = 平移视野。
      // 记下起始屏幕坐标，mousemove 时按像素差直接加到 pan 上（不经过 svgPoint，
      // 因为平移本身就是在改变 svgPoint 的基准，不能自我引用）。
      panState = {
        startX: evt.clientX,
        startY: evt.clientY,
        panX: panX,
        panY: panY,
        moved: false
      };
      const svgEl = document.getElementById("main-svg");
      if (svgEl) svgEl.classList.add("panning");
    }
  });

  // 中键在 Chrome 上默认会触发"自动滚动"圆圈，拖完还会被当成一次点击 —— 一并掐掉
  svg.addEventListener("auxclick", function (evt) {
    if (evt.button === 1) { evt.preventDefault(); evt.stopPropagation(); }
  });

  // 从工具面板拖入 → 在画布上松手即创建
  svg.addEventListener("mouseup", function (evt) {
    if (dragState && dragState.kind === "create") {
      const type = dragState.type;
      dragState = null;
      const p = svgPoint(evt);
      createNode(type, snap(p.x - NODE_W / 2), snap(p.y - NODE_H / 2));
    }
  });

  document.addEventListener("mousemove", function (evt) {
    // T027 中键拖画面：优先级最高 —— 即使左键正拖着线，也按中键的位移走
    if (middlePan) {
      panX = nextPan(middlePan.panX, evt.clientX - middlePan.startX);
      panY = nextPan(middlePan.panY, evt.clientY - middlePan.startY);
      updateCanvasSize();
      // 画面动了 → 指针底下的逻辑坐标也变了：预览线终点、落点高亮要跟着重算，
      // 否则松手会落到"看起来不是那儿"的块上
      if (dragConn) updateDragHover(evt);
      return;
    }

    // phase3-update2-006：拖拽拉线优先处理（与节点移动互斥）
    if (dragConn) {
      updateDragHover(evt);
      return;
    }
        // 抓住画布拖动：鼠标往右，内容往右。pan 是屏幕像素，位移不再除以 zoom。
    if (panState) {
      panX = nextPan(panState.panX, evt.clientX - panState.startX);
      panY = nextPan(panState.panY, evt.clientY - panState.startY);
      panState.moved = true;
      updateCanvasSize();
      return;
    }
    if (!dragState || dragState.kind !== "move") return;
    const n = findNode(dragState.nodeId);
    if (!n) return;
    const p = svgPoint(evt);
    n.x = snap(p.x - dragState.offsetX);
    n.y = snap(p.y - dragState.offsetY);
    dragState.moved = true;
    moveNodeVisual(n);
  });

  document.addEventListener("mouseup", function (evt) {
    // T027 中键松开 → 只结束"中键平移"这一件事。
    // 必须放在 dragConn 之前：拖线途中松中键，不能把连线也一起结束掉。
    if (middlePan && evt.button === 1) {
      const svgEl = document.getElementById("main-svg");
      if (svgEl) svgEl.classList.remove("panning");
      middlePan = null;
      return;
    }

    // phase3-update2-006：松手结束拖拽拉线
    if (dragConn) {
      finishDragConnection(evt);
      return;
    }
    // phase3-update2-007：松手结束平移
    if (panState) {
      const svgEl = document.getElementById("main-svg");
      if (svgEl) svgEl.classList.remove("panning");
      panState = null;
      return;
    }
    if (!dragState) return;
    if (dragState.kind === "create") {
      dragState = null; // 松手位置不在画布上 → 取消
      return;
    }
    if (dragState.kind === "move") {
      const id = dragState.nodeId;
      const moved = dragState.moved;
      dragState = null;
      render();
      if (moved) debouncedSync(id);
    }
  });
}

function bindKeyboard() {
  document.addEventListener("keydown", function (evt) {
    const tag = (evt.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") return;

    // BOM 面板打开时：Esc 关闭面板，其余按键不下传到画布（避免误删节点）
    if (isBomOpen()) {
      if (evt.key === "Escape") {
        evt.preventDefault();
        closeBom();
      }
      return;
    }

    // Esc：优先取消正在进行的拖拽拉线，其次退出连线模式，再次取消选中连线
    if (evt.key === "Escape" || (evt.ctrlKey && (evt.key === "z" || evt.key === "Z"))) {
      if (dragConn) {
        evt.preventDefault();
        const svg = document.getElementById("main-svg");
        if (svg) svg.classList.remove("connecting");
        endDragConnection();
        setStatus("已取消连线");
        return;
      }
      if (connectionMode) {
        evt.preventDefault();
        exitConnectionMode("已取消连线");
        return;
      }
      if (selectedConnection) {
        evt.preventDefault();
        clearConnectionSelection(true);
        return;
      }
    }

    // v1.5：Ctrl+D 复制当前选中的块（出线不带、关联清空）。
    // 必须 preventDefault —— 否则会被浏览器当成「加入书签」。
    if (evt.ctrlKey && (evt.key === "d" || evt.key === "D")) {
      evt.preventDefault();
      if (selectedNodeId !== null && selectedNodeId !== undefined) copySelectedNode();
      return;
    }

    if (evt.key !== "Delete") return;

    // 选中连线时 Delete 优先删连线
    if (selectedConnection) {
      const c = selectedConnection;
      removeConnection(c.sourceId, c.actionType, c.targetId);
      return;
    }
    if (selectedNodeId === null || selectedNodeId === undefined) return;
    deleteSelectedNode();
  });
}

function bindProperties() {
  const nameEl = document.getElementById("prop-name");
  const typeEl = document.getElementById("prop-type");
  const notesEl = document.getElementById("prop-notes");

  // 名称 / 类型 / 备注：**改了就自动落库**（v1.5 修正）。
  // 以前这三处只写内存 + render()，唯一写盘点是属性面板的「保存」按钮 ——
  // 用户改完名一刷新就白改（实测复现）。而「保存项目信息」只存项目名/设备名/描述，
  // 跟节点无关，最容易被误当成长保存。
  // 走 debouncedSync：payload 含 name/type/notes/executors/detections/canvas，
  // **不含 flow/outcomes**，服务端按字段部分合并，不会冲掉流程与连线。
  if (nameEl) nameEl.addEventListener("input", function () {
    const n = findNode(selectedNodeId);
    if (n) { n.name = nameEl.value; render(); debouncedSync(n.node_id); }
  });
  if (typeEl) typeEl.addEventListener("change", function () {
    const n = findNode(selectedNodeId);
    if (n) {
      n.type = typeEl.value;
      if (n.type === "branch") normalizeBranchOutcomes(n);
      else ensureFlow(n);
      render();
      syncNodeAll(n.node_id);
    }
  });
  if (notesEl) notesEl.addEventListener("input", function () {
    const n = findNode(selectedNodeId);
    if (n) { n.notes = notesEl.value; debouncedSync(n.node_id); }
  });
  const addBtn = document.getElementById("btn-add-conn");
  if (addBtn) addBtn.addEventListener("mousedown", function (evt) { evt.preventDefault(); });
}

function bindZoom() {
  const svg = document.getElementById("main-svg");
  // phase3-update2-007：
  //   Ctrl + 滚轮 → 缩放（以鼠标位置为锚点，缩放时视野不跑偏）
  //   裸滚轮     → 交给容器原生滚动（.canvas-container 已有 overflow:auto）
  // 之前的问题是 `if (!evt.ctrlKey) return` 虽然提前返回，但监听器仍挂在 SVG 上，
  // 滚轮事件被 SVG 截住后不会再冒泡给容器，导致不按 Ctrl 就完全翻不动。
  // 现在不按 Ctrl 时**不拦截、不 preventDefault**，让原生滚动正常生效。
  svg.addEventListener("wheel", function (evt) {
    if (!evt.ctrlKey && !evt.metaKey) return;      // 裸滚轮：放行给原生滚动

    evt.preventDefault();

    const dir = evt.deltaY < 0 ? 1 : -1;
    const oldZoom = zoom;
    zoom = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, Number((zoom + dir * ZOOM_STEP).toFixed(3))));
    if (zoom === oldZoom) return;                   // 已到上下限，不再补偿

    // 以鼠标为锚点缩放：保证光标下的内容位置不动
    const r = svg.getBoundingClientRect();
    const anchorX = evt.clientX - r.left;
    const anchorY = evt.clientY - r.top;
    // 屏幕锚点对应的逻辑坐标（缩放前）
    const logicalX = (anchorX - panX) / oldZoom;
    const logicalY = (anchorY - panY) / oldZoom;
    panX = anchorX - logicalX * zoom;
    panY = anchorY - logicalY * zoom;

    updateCanvasSize();
  }, { passive: false });

  window.addEventListener("resize", function () { render(); });
}

// phase3-update2-006：点弹窗以外的地方 → 关掉弹窗并退出连线模式，
// 避免弹窗成为"关不掉的黑狗皮膏药"
function bindPopupDismiss() {
  document.addEventListener("mousedown", function (evt) {
    const popup = document.getElementById("conn-type-popup");
    if (!popup || popup.style.display === "none") return;
    if (popup.contains(evt.target)) return;      // 点弹窗内部 → 交给按钮自己处理
    exitConnectionMode("已取消连线");
  }, true);
}

// ====== 启动 ======
function init() {
  const svg = document.getElementById("main-svg");
  if (svg) {
    ensureMarkerDefs();
    drawGrid(svg, svg.clientWidth || 2000, svg.clientHeight || 2000);
  }
  bindToolbar();
  bindCanvas();
  bindKeyboard();
  bindProperties();
  bindFlowBindings();
  // phase3-update2-005 T009：前置条件器件列表已整体下线（原 bindEntryDevices）
  bindConnectPopup();
  bindBom();
  bindFileOpen();       // phase3-update2-009：「打开…」文件选择器
  bindZoom();
  bindPopupDismiss();  // phase3-update2-006：弹窗外部点击关闭
  bindSignalFields();   // 信号角色 / 器件卡片列表（phase3-update2-003）
  bindRelatedAction();  // T014 重构：关联动作下拉（双向气缸入口 + 自动填充）
  bindDeviceLibrary();  // 器件库面板（phase3-update2-003）
  refreshTypeSelects(); // 补上已登记的自定义类型（phase3-update2-001）
  loadTypeLibrary();
  bindProjectInfo();    // 设备基础信息区（phase3-update）
  loadProjectInfo();
  restoreOpenedFileHandle();  // 恢复上次记住的工程文件句柄（自动写回用）
  loadNodes();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
