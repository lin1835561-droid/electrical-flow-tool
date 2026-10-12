# Task: phase3-004 — 连线功能

## 基本信息

| 字段 | 内容 |
|------|------|
| **task_id** | `phase3-004` |
| **title** | 连线功能 |
| **status** | `ASSIGNED` |
| **assigned_to** | WorkBuddy |
| **created_by** | Claude (Manager) |
| **depends_on** | `phase3-003` |
| **created_at** | 2026-10-06 |

## 目标

在 SVG 画布上实现 SFC 节点的连线功能：
1. 用户可以通过 UI 界面为两个节点创建连线（成功路径/失败路径）
2. 连线自动计算起点和终点坐标（从源节点的右侧到目标节点的左侧或中心）
3. 连线显示在 connections-layer，样式为虚线 + 箭头
4. 节点选中后显示"出线"按钮，点击后连接到目标节点
5. 连线信息持久化到后端（需要在 SCHEMA.md 的 Node.outcomes 中体现）

## 需要读取的文件

| 文件 | 用途 |
|------|------|
| `D:\Projects\electrical-flow-tool\tasks\done\task-phase3-003-done.json` | 确认上一步交付物的代码结构 |
| `D:\Projects\electrical-flow-tool\templates\index.html` | 现有页面结构（需扩展出连线UI） |
| `D:\Projects\electrical-flow-tool\static\js\editor.js` | 核心编辑器逻辑（需扩展连线功能） |
| `D:\Projects\electrical-flow-tool\static\js\svg-render.js` | SVG 渲染引擎（已有 drawConnection 占位） |
| `D:\Projects\electrical-flow-tool\static\css\style.css` | 现有样式系统 |
| `D:\Projects\electrical-flow-tool\core\schema.py` | Outcome 数据类定义 |
| `docs\SCHEMA.md` | 连线相关的 Schema 定义（Node.outcomes, Flow 字段） |

## 产出物

以下文件会被修改：

```
templates/index.html                  ← 修改：新增连线 UI 控件
static/js/editor.js                   ← 修改：添加连线状态管理 + 连线交互
static/js/svg-render.js               ← 修改：完善 drawConnection 实现 + 连线重绘
static/css/style.css                  ← 修改：连线相关样式
```

**绝对不改动**：任何 Python 后端文件（app.py, core/*, config.py）、data目录、文档文件。
**注意**：Phase3-003 创建的 .bak 备份文件不动。

## 具体实现要求

### SCHEMA 理解

每个 Node 有一个 `outcomes` 数组，包含多个 Outcome 对象：
```json
{
  "condition": "",         // 出线条件描述
  "target_node": null,     // 目标节点的 node_id（整型或null）
  "action_type": ""        // "on_success" | "on_fail"
}
```

同时每个 Node 有一个 `flow` 对象，包含：
```json
{
  "entry_condition": "",           // 进入条件
  "on_success_next_step": null,    // 成功→下一个节点ID
  "on_fail_action": "alarm_stop",  // 失败动作
  "on_fail_next_step": null,       // 失败→下个节点ID
  "timeout_ms": 5000
}
```

**连线 = 建立 target_node 的引用关系**。一个 Node 可以有最多两条出线：一条 on_success，一条 on_fail。

### SVG 连线实现

现有的 `drawConnection()` 需要完善为真实的连线绘制：

1. **起点计算**：从源节点 shape 的中心右侧 `(x + width, y + height/2)`
2. **终点计算**：从目标节点 shape 的左侧中心 `(x, y + height/2)` 或顶部中心（如果 target 是 merge/end）
3. **连线样式**：实线或虚线（on_success = 实线 #6f6f6f，on_fail = 虚线 #ff6b6b）
4. **箭头**：在终点方向添加箭头标记（使用 SVG marker）
5. **标签**：连线上标注 "✓成功" 或 "✗失败"

```javascript
// 完善后的 drawConnection 签名
function drawConnection(conn, sourceNode, targetNode) {
  // conn = { actionType: 'on_success'|'on_fail', sourceId: N, targetId: M }
  // 返回 <path> 元素（含箭头和标签）
}
```

### 连线交互流程

1. **选中节点 → 显示"出线"按钮**：在属性面板底部或 SVG 节点周围出现"+"号手柄
2. **点击"+连接"**：进入连线模式，鼠标变为十字光标，提示用户选择目标节点
3. **点击目标节点**：弹出"成功路径 / 失败路径"选项
4. **选择类型后**：创建连线记录，触发 PUT /api/nodes/<id> 保存 outcomes
5. **取消连线**：Ctrl+Z 或点击已存在的连线删除

### Editor.js 新增模块

```javascript
let connectionMode = false;  // 是否处于连线模式中
let connectionSourceId = null;  // 连线的源节点 ID

// ====== 连线 UI ======
function showConnectButton(nodeEl, nodeId)  // 在选中节点旁添加 "+" 按钮
function enterConnectionMode(sourceId)        // 进入连线模式
function exitConnectionMode()                 // 退出连线模式
function createConnection(fromId, toId, actionType)  // 创建连线（调用 PUT 保存）
function removeConnection(nodeId, actionType)        // 移除某条出线

// ====== 连线渲染增强 ======
function redrawConnections(nodes)  // 遍历所有节点的 outcomes，绘制连线
```

### Index.html 修改

在属性面板增加"出线管理"区域：

```html
<div id="connection-section" style="display:none;">
  <h4>出线</h4>
  <button class="btn-add-conn" onclick="startConnect()">+ 连接节点</button>
  <div id="connections-list"></div>
  <hr>
</div>
```

### Style.css 修改

新增：
- `.btn-add-conn` — 绿色背景（#28a745），圆角按钮
- 连线样式 — 实线（on_success）和虚线（on_fail）带箭头
- 连线标签文字样式
- 连线选中态高亮

## 约束条件

1. **纯前端实现** — 不修改任何后端代码
2. **复用 phase3-003 的代码架构** — 不重写现有逻辑
3. **连线数据存在后端** — 通过 PUT 更新节点的 `outcomes` 和 `flow` 字段
4. **至少支持一种连线类型实现** — on_success 先做出来，on_fail 预留
5. **连线跟随节点移动** — 拖动节点时连线自动重新计算并更新

## 自检清单

必须逐项通过，不能跳过：

- [ ] 浏览器打开页面，看到一个 Step 节点（来自 phase3-002 测试数据或新建）
- [ ] 选中该节点后，属性面板出现"+连接节点"按钮
- [ ] 点击"+连接节点"进入连线模式，鼠标变十字光标
- [ ] 在空白画布上点击（无目标节点），自动退出连线模式（正确消错）
- [ ] 再点另一个节点作为目标，弹出"成功路径 / 失败路径"选择
- [ ] 选择"成功路径"后，连线创建成功，PUT /api/nodes/<id> 返回 200
- [ ] 连线在画布上显示为虚线/实线 + 箭头 + "✓成功" 标签
- [ ] 拖动其中一个端点节点，连线跟随自动重算位置
- [ ] 删除目标节点后，源节点的对应连线自动消失（级联清理）
- [ ] `python app.py` 启动正常，无报错

如果任何一项失败，修复后再重新检查。不要报告"通过了"。

## 完成标准

全部自检项通过后，写入结果报告：

```
tasks/done/task-phase3-004-done.json
```

然后通知 Claude（Manager）验收。
