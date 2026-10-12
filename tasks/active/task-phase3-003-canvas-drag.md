# Task: phase3-003 — SVG画布与节点拖拽

## 基本信息

| 字段 | 内容 |
|------|------|
| **task_id** | `phase3-003` |
| **title** | SVG画布与节点拖拽 |
| **status** | `ASSIGNED` |
| **assigned_to** | WorkBuddy |
| **created_by** | Claude (Manager) |
| **depends_on** | `phase3-002` |
| **created_at** | 2026-10-06 |

## 目标

在前端实现一个可交互的 SVG 画布，用户可以：
1. 看到空白 SVG 画布区域
2. 从侧边栏工具面板拖入节点到画布上
3. 在画布上拖动已存在的节点（移动位置）
4. 点击节点选中它（显示选中状态）
5. 按 Delete 键删除选中的节点

所有操作通过 AJAX 与后端 Node CRUD API 同步。

## 需要读取的文件

| 文件 | 用途 |
|------|------|
| `D:\Projects\electrical-flow-tool\templates\index.html` | 现有页面结构（需要扩展为三栏布局） |
| `D:\Projects\electrical-flow-tool\core\schema.py` | Node 数据结构定义 |
| `D:\Projects\electrical-flow-tool\app.py` | 现有路由入口 |
| `D:\Projects\electrical-flow-tool\static\js\editor.js` | 前端编辑逻辑占位（需要重写） |
| `D:\Projects\electrical-flow-tool\static\js\svg-render.js` | SVG 渲染辅助函数（需要重写） |
| `D:\Projects\electrical-flow-tool\static\css\style.css` | 样式占位（需要重写） |

## 产出物

以下文件会被修改或新增：

```
templates/
└── index.html                    ← 修改：三栏布局 + SVG画布
static/
├── css/
│   └── style.css                 ← 修改：完整样式系统
└── js/
    ├── editor.js                 ← 修改：核心编辑器逻辑
    └── svg-render.js             ← 修改：SVG节点绘制+连线计算
```

**绝对不改动**：任何 Python 后端文件（app.py, core/*, config.py）、data目录、文档文件。

## 具体实现要求

### 整体布局 — 三栏

```
┌─────────────────────────────────────────────────────┐
│  Header: "电气流程工具"                               │
├──────────┬──────────────────────────┬───────────────┤
│          │                          │               │
│  工具面板  │     SVG 画布区            │   属性面板     │
│          │                          │              │
│ [step]   │   ████████               │  名称: ________│
│ [merge]  │   ██  noded ████████    │  类型: [▼]     │
│ [branch] │   ██                       │  ...          │
│ [end]    │                           │               │
│          │   （用户可拖拽节点到这里）     │               │
│          │                          │               │
├──────────┴──────────────────────────┴───────────────┤
│  底部状态栏: 选中节点ID | 总节点数 | Zoom %           │
└─────────────────────────────────────────────────────┘
```

- 工具面板固定宽度 180px，位于左侧
- 画布区域自动填充剩余空间
- 属性面板固定宽度 260px，位于右侧
- 使用 CSS Flexbox 布局

### index.html 修改

在现有 `<div id="app"></div>` 内替换为完整的 HTML 结构：

```html
<div class="container">
  <header class="header">电气流程工具</header>
  <div class="workspace">
    <!-- 左侧工具面板 -->
    <aside class="toolbar">
      <h3>元件库</h3>
      <div class="tool-item" data-type="step">● Step</div>
      <div class="tool-item" data-type="merge">◆ Merge</div>
      <div class="tool-item" data-type="branch">◇ Branch</div>
      <div class="tool-item" data-type="end">■ End</div>
    </aside>

    <!-- 中间画布区域 -->
    <main class="canvas-container">
      <svg id="main-svg" xmlns="http://www.w3.org/2000/svg">
        <g id="grid-layer"></g>
        <g id="connections-layer"></g>
        <g id="nodes-layer"></g>
        <g id="selection-layer"></g>
      </svg>
    </main>

    <!-- 右侧属性面板 -->
    <aside class="properties-panel" id="properties-panel">
      <h3>属性</h3>
      <p class="no-selection">请选择一个节点</p>
      <div id="node-properties" style="display:none;">
        <label>名称</label>
        <input type="text" id="prop-name" />
        <label>类型</label>
        <select id="prop-type">
          <option value="step">Step</option>
          <option value="merge">Merge</option>
          <option value="branch">Branch</option>
          <option value="end">End</option>
        </select>
        <label>备注</label>
        <textarea id="prop-notes" rows="4"></textarea>
        <button class="btn-save" onclick="saveNode()">保存</button>
        <button class="btn-delete" onclick="deleteSelectedNode()">删除</button>
      </div>
    </aside>
  </div>
  <footer class="status-bar" id="status-bar">就绪</footer>
</div>
<script src="/static/js/svg-render.js"></script>
<script src="/static/js/editor.js"></script>
```

### static/css/style.css — 完整样式

必须包含：
1. 三栏 Flexbox 布局的基础样式
2. `.toolbar` — 深色背景（#1e1e1e），白色文字，工具项有 hover 效果
3. `.canvas-container` — 灰色背景（#2d2d2d），占满剩余空间，overflow: auto
4. SVG 网格底纹 — 通过 JS 生成 20x20 的小方格图案
5. `.tool-item` — 可拖拽视觉效果（cursor: grab，hover变色）
6. SVG 节点形状：
   - step → 矩形（rect），圆角 rx=4
   - merge → 菱形（polygon/polyline）
   - branch → 梯形
   - end → 实心矩形
7. 选中态 — 蓝色描边（#007aff）+ 外发光
8. 默认配色方案（后续可以主题切换，但基础深色主题必须可用）

### static/js/editor.js — 核心编辑器逻辑

必须实现的模块：

```javascript
// ====== 全局状态 ======
let nodes = [];          // 画布上的节点数组 {id, x, y, type}
let selectedNodeId = null;
let nextId = 1;          // 用于前端临时分配ID，持久化时由后端生成
let dragState = null;    // {type, offsetX, offsetY} 或 {nodeId, startX, startY}

// ====== Drag from Toolbar ======
// 当从工具面板拖入节点时：
// 1. mousedown on .tool-item → 记录要创建的 type
// 2. mouseup on #main-svg → 在 SVG 坐标下创建新节点 {node_id: null, x, y, type, name}
// 3. 调用 POST /api/nodes 保存到后端
// 4. 成功后将返回的 node_id 写入本地 nodes 数组

// ====== Drag Node in Canvas ======
// 1. mousedown on node → 判断是否点击到节点内部 → 启动拖拽
// 2. mousemove on document → 更新节点的 x,y，重绘
// 3. mouseup on document → 结束拖拽，触发自带防抖（500ms后同步到后端 PUT）

// ====== Selection ======
// 1. click on node → 选中，显示蓝色边框，更新属性面板
// 2. click on empty canvas → 取消选中
// 3. keydown DELETE → 删除选中节点，调用 DELETE /api/nodes/<id>

// ====== 属性面板绑定 ======
// 属性面板各字段变化时，实时更新本地 nodes 状态
// 点击"保存"按钮 → PUT /api/nodes/<id>

// ====== Grid snapping ======
// 节点吸附到 20x20 网格（偏移取整到 20 的倍数）
```

关键事件处理：
- `mousedown` — 区分工具面板拖入 vs 已有节点拖拽 vs 选择
- `mousemove/mouseup` — 驱动拖拽和释放
- `keydown` — DELETE 键触发删除
- `wheel` — Ctrl+滚轮调整缩放比例（基础实现即可，先不做精细缩放）

### static/js/svg-render.js — SVG绘制引擎

必须实现的功能：

```javascript
// 绘制网格底纹
function drawGrid(svgElement, width, height)

// 根据类型绘制节点图形并返回该 <g> 元素的引用
function drawNode(nodeGroup, nodeId, x, y, w, h, type, isSelected)

// 清除画布所有层
function clearCanvas()

// 重绘整个画布（全量刷新）
// 顺序：grid → connections → nodes → selection
function renderAll(nodes, connections, selectedId)
```

节点尺寸建议：宽 160px × 高 50px。

## 约束条件

1. **纯前端实现** — 不修改任何后端代码（app.py, core/, data/）
2. **原生 JavaScript** — 不引入 Vue/React/jQuery 等框架，V1 保持最小依赖
3. **深色主题** — IDE 风格配色（VS Code 风格暗色）
4. **中文友好** — 界面文本全部用中文（标题"电气流程工具"、按钮"保存""删除"等）
5. **API 调用严格使用之前 Task 创建的 `/api/nodes` 端点** — 不得自创 URL
6. **节点必须能保存到后端** — 页面刷新后数据会丢失（前端无需 localStorage），但单次操作内应能持久化到服务器
7. **拖拽流畅度** — 节点拖拽时应跟随鼠标移动，无卡顿

## 自检清单

必须逐项通过，不能跳过：

- [ ] 浏览器打开 `http://localhost:5000/`，能看到三栏布局和 SVG 画布
- [ ] 从左侧工具面板拖入一个 Step 节点，节点出现在 SVG 画布上
- [ ] 在画布中已有的节点，可以用鼠标拖动它移动位置
- [ ] 点击节点，节点显示蓝色选中边框，右侧属性面板出现表单
- [ ] 点击空白区域，节点取消选中
- [ ] 选中节点后按 Delete 键，节点被删除，后端 DELETE 请求成功（200）
- [ ] 在属性面板修改名称，点击"保存"按钮，PUT 请求成功（200），返回的 JSON 格式正确
- [ ] 新建两个不同形状的节点（如 merge 菱形的、end 矩形的），SVG 图形与预期一致
- [ ] 界面中文显示正常，无乱码/方块
- [ ] `python app.py` 启动正常，控制台无报错

如果任何一项失败，修复后再重新检查。不要报告"通过了"。

## 完成标准

全部自检项通过后，写入结果报告：

```
tasks/done/task-phase3-003-done.json
```

然后通知 Claude（Manager）验收。
