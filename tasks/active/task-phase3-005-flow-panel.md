# Task: phase3-005 — 属性面板增强与失败处理分支

## 基本信息

| 字段 | 内容 |
|------|------|
| **task_id** | `phase3-005` |
| **title** | 属性面板增强与失败处理分支 |
| **status** | `ASSIGNED` |
| **assigned_to** | WorkBuddy |
| **created_by** | Claude (Manager) |
| **depends_on** | `phase3-004` |
| **created_at** | 2026-10-06 |

## 目标

在现有属性面板基础上，增加完整的失败处理分支配置能力：
1. 属性面板中可编辑节点的 flow 字段（进入条件、成功去向、失败动作、失败去向、超时时间）
2. 失败动作类型选择器（alarm_stop / alarm_pause / retry / ignore / rollback）
3. 失败去向节点下拉选择器
4. 超时时间输入框（毫秒，默认 5000）
5. 所有修改实时保存到后端 PUT /api/nodes/<id>

## 需要读取的文件

| 文件 | 用途 |
|------|------|
| `D:\Projects\electrical-flow-tool\tasks\done\task-phase3-004-done.json` | 确认上一步交付物的代码结构 |
| `D:\Projects\electrical-flow-tool\templates\index.html` | 现有页面结构（含 connection-section） |
| `D:\Projects\electrical-flow-tool\static\js\editor.js` | 核心编辑器逻辑 |
| `D:\Projects\electrical-flow-tool\core\schema.py` | Flow 数据类定义 |
| `D:\Projects\electrical-flow-tool\static\css\style.css` | 现有样式 |

## 产出物

以下文件会被修改：

```
templates/index.html                 ← 修改：扩展属性面板为失败处理区域
static/js/editor.js                  ← 修改：flow 字段绑定 + 保存
static/css/style.css                 ← 修改：flow 区域样式
```

**绝对不改动**：任何 Python 后端文件（app.py, core/*, config.py）、data目录、文档文件。
**备份规则**：不重复创建 `.bak`（已有）。

## 具体实现要求

### index.html 修改

在现有的 connection-section 之后（或作为其子区域），添加 flow 编辑区：

```html
<div id="flow-section" style="display:none;">
  <h4>流程控制</h4>
  
  <label>进入条件</label>
  <input type="text" id="flow-entry-condition" placeholder="例如：按钮被按下" />
  
  <label>成功→下一个节点</label>
  <select id="flow-success-target">
    <option value="">无（结束）</option>
  </select>
  <small>成功路径已连接至 <span id="flow-success-target-label"></span></small>
  
  <label>失败动作</label>
  <select id="flow-fail-action">
    <option value="alarm_stop">报警停止</option>
    <option value="alarm_pause">报警暂停</option>
    <option value="retry">重试</option>
    <option value="ignore">忽略</option>
    <option value="rollback">回滚</option>
  </select>
  
  <label>失败→下一个节点</label>
  <select id="flow-fail-target">
    <option value="">无</option>
  </select>
  <small>当前指向：<span id="flow-fail-target-label">未设置</span></small>
  
  <label>超时（毫秒）</label>
  <input type="number" id="flow-timeout-ms" value="5000" min="100" step="100" />
  
  <button class="btn-save-flow" onclick="saveFlow()">保存流程</button>
</div>
```

注意：成功/失败去向的选择器需要从当前画布上的其他节点动态填充。

### editor.js 修改

新增模块（在现有连线相关状态后面）：

```javascript
// ====== 失败处理面板（phase3-005）======

let autoSaveTimer = null;

// 当选中节点变化时，刷新 flow-section 的所有字段和选项
function refreshFlowSection() {
  // 1. 如果没选中节点 → hide section
  // 2. 填充各字段值
  // 3. 构建成功去向的下拉选项（遍历 nodes，排除自身）
  // 4. 构建失败去向的下拉选项
  // 5. 根据 node.flow 填充 current values
}

// 当任一字段变化时，更新本地 nodes 状态
function bindFlowBindings() {
  // 进入条件 input → onInput → update n.flow.entry_condition → render
  // 成功去向 select → onChange → update n.flow.on_success_next_step → debounced save
  // 失败动作 select → onChange → update n.flow.on_fail_action → debounced save
  // 失败去向 select → onChange → update n.flow.on_fail_next_step → debounced save
  // 超时 input → onInput → update n.flow.timeout_ms → debounced save
  // debounce 500ms，统一调用 debouncedFlowSync(nodeId)
}

// 保存流程到后端
async function saveFlow() {
  const n = findNode(selectedNodeId);
  if (!n || !n.flow) return;
  try {
    const res = await fetch("/api/nodes/" + n.node_id, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ flow: n.flow })
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const saved = await res.json();
    n.flow = saved.flow || n.flow;
    setStatus("流程已保存");
  } catch (err) {
    setStatus("流程保存失败：" + err.message);
  }
}

// 防抖同步 flow（500ms）
function debouncedFlowSync(nodeId) {
  clearTimeout(syncTimers[nodeId + '_flow']);
  syncTimers[nodeId + '_flow'] = setTimeout(async function () {
    const n = findNode(nodeId);
    if (!n || !n.flow) return;
    try {
      await fetch("/api/nodes/" + n.node_id, {
        method: "PUT",
        headers: { "Content-Type: application/json" },
        body: JSON.stringify({ flow: n.flow })
      });
    } catch (err) { /* silent */ }
  }, 500);
}
```

### CSS 修改

新增：
- `#flow-section` — 与其他面板一致的边距和内边距
- `#flow-section small` — 灰色辅助文字，字号 11px
- `.btn-save-flow` — 绿色按钮（#28a745），与其他按钮风格一致
- `#flow-fail-section` 特殊视觉提示 — 失败相关字段用红色边框高亮

## 约束条件

1. **纯前端实现** — 不修改任何后端代码
2. **复用 phase3-003/004 的代码架构** — 不重写现有逻辑
3. **失败动作类型必须来自 schema.py 的 FAIL_ACTIONS 常量**：`["alarm_stop", "alarm_pause", "retry", "ignore", "rollback"]`
4. **成功/失败去向下拉框动态生成** — 遍历 nodes 列表，排除当前节点自身
5. **debounced save 防止频繁请求** — 500ms 防抖
6. **保留现有功能不变** — 不能影响拖拽、连线、删除等已有交互

## 自检清单

必须逐项通过，不能跳过：

- [ ] 浏览器打开页面，选中一个已有节点后出现「流程控制」区域
- [ ] 「失败动作」下拉框有 5 个选项（alarm_stop/alarm_pause/retry/ignore/rollback）
- [ ] 「超时」输入框默认为 5000
- [ ] 「成功→下一个节点」下拉框列出除自身外的所有节点
- [ ] 「失败→下一个节点」下拉框列出除自身外的所有节点
- [ ] 修改成功去向为某节点，点击「保存流程」→ PUT 200
- [ ] 刷新页面后验证该节点保留了刚才设置的 flow 值
- [ ] 修改失败动作为 retry，不手动保存，等待 600ms 后自动 PUT 200（防抖生效）
- [ ] 删除某个节点后，其他节点的流向选择器中不再包含该节点（级联清理）
- [ ] `python app.py` 启动正常，无报错

如果任何一项失败，修复后再重新检查。不要报告"通过了"。

## 完成标准

全部自检项通过后，写入结果报告：

```
tasks/done/task-phase3-005-done.json
```

然后通知 Claude（Manager）验收。
