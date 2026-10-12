# Phase 3 — 执行器/检测元件表单 + 设备信息区

> 建立于: 2026-10-06
> **仓库根目录**: `D:\Projects\electrical-flow-tool\`
> **所有相对文件路径均相对于此目录**
> **基于**: Phase3 已完成的 6 个 Task（骨架在 `templates/index.html` + `static/js/editor.js` + `static/css/style.css`）
> ⚠️ **这不是从头重写！是在现有代码上 ADD-ON。现有的拖拽/连线/SVG渲染/BOM导出/流程控制功能一行都不要动。**

---

## 背景

Phase3 骨架（6个 Task）已完成。现有代码在：
- `templates/index.html` — 已有 header + toolbar(SVG画布) + 属性面板(含名称/类型/备注 flow-section/出线管理) + BOM模态框
- `static/js/editor.js` — 已有 CRUD API 调用、SVG渲染、拖拽、连线、BOM逻辑、flowSection 绑定
- `static/css/style.css` — 已有三栏布局样式、节点形状、连线、BOM表格
- `core/schema.py` — 已有 Node/Executor/Detection/Flow 等 dataclass，`function` 字段尚未添加
- `core/node_api.py` — 已有 CRUD 端点，PUT 支持嵌套字段合并
- `app.py` — 已有 GET /api/project，**缺少 POST/PUT**

**本次改动范围仅限以上文件。** 以下文件/功能 **严禁修改**：
- ❌ `static/js/svg-render.js` — SVG 渲染器不动
- ❌ 拖拽创建节点的交互逻辑 (`bindToolbar`, `bindCanvas`)
- ❌ 连线相关逻辑 (`startConnect`, `createConnection`, `cascadeCleanup`)
- ❌ BOM 导出逻辑 (`openBom`, `renderBomTable`, `exportBomCsv`)
- ❌ 键盘事件 (`bindKeyboard`)
- ❌ 缩放 (`bindZoom`)

所有新 section 插入到属性面板内 `<div id="node-properties">` 中，位于现有 flow-section 之前、删除按钮之后。不改变三栏主布局。

---

## 文件清单

| 文件 | 变更类型 | 说明 |
|------|---------|------|
| `core/schema.py` | 修改（仅追加） | 新增 FUNCTION_ENUMS/FUNCTION_NAMES；Node class 加 function 字段 |
| `core/node_api.py` | 修改（仅追加） | `_OPTIONAL_FIELDS` 加 "function"；不改变现有端点逻辑 |
| `app.py` | 修改（仅追加） | 在现有 GET /api/project 之后添加 POST+PUT，不动已有代码 |
| `templates/index.html` | 修改（仅追加） | 在 `#node-properties` 内插 executor-section/detection-section/function-select；header 下方插 project-info-bar |
| `static/js/editor.js` | 修改（仅追加） | 新增 executor/detection/function 绑定函数 + saveNode/debouncedSync 扩展；**不动**现有 render/loadNodes/bindToolbar/等函数 |
| `static/css/style.css` | 修改（仅追加） | 新增 section 样式，不覆盖已有选择器 |

---

## Task 1: 后端 Schema 适配

### 1.1 `core/schema.py` — 新增函数字段枚举 + 放宽 executor.type

```python
# 在现有 NODE_TYPES 常量附近添加
FUNCTION_ENUMS = ("actuator_output", "status_feedback", "safety_input", "operator_action", "alarm_output", "other")
FUNCTION_NAMES = {
    "actuator_output": "执行动作（DO）",
    "status_feedback": "状态反馈（DI）",
    "safety_input": "安全保护（DI）",
    "operator_action": "人工操作（DI）",
    "alarm_output": "报警指示（DO）",
    "other": "其他"
}

# Node dataclass 新增 function 字段
@dataclass
class Node:
    """SFC 节点 = 一个设备动作。"""
    node_id: int = 0
    name: str = ""
    type: str = "step"
    function: str = "other"          # ← 新增
    executor: Executor = field(default_factory=Executor)
    detection: Detection = field(default_factory=Detection)
    flow: Flow = field(default_factory=Flow)
    outcomes: list[Outcome] = field(default_factory=list)
    notes: str = ""
```

### 1.2 `node_api.py` — 更新 _OPTIONAL_FIELDS 和 _NESTED_FIELDS

```python
# _OPTIONAL_FIELDS 增加 "function"（它不是嵌套结构，但属于可选字段，PUT时允许不传则不变）
_OPTIONAL_FIELDS = ("function", "executor", "detection", "flow", "outcomes", "notes")

# _NESTED_FIELDS 不变（executor/detection/flow 已包含）
```

### 1.3 移除 EXECUTOR_TYPES 硬校验

当前 `create_node` 和 `update_node` 只对 `type`（SFC类型）做了 enum 校验。**不要对 `executor.type` 做硬校验**——它是开放字符串。如果当前代码中有隐含校验也请移除。

`DETECTION_SIGNAL_TYPES` 同理，改为宽松处理（仅作为下拉选项参考，不再用于 API 校验）。

---

## Task 2: 后端项目 API 扩展

### 2.1 `app.py` — 增加 /api/project 的 POST+PUT 端点

已有 `GET /api/project` 返回 `empty_project()`。需要补充：

```python
@app.route("/api/project", methods=["POST"])
def update_project():
    """保存项目元信息到 nodes.json 中的 project 字段。"""
    ...

@app.route("/api/project", methods=["PUT"])
def update_project_put():
    """同 POST，保持兼容性。"""
    ...
```

实现要点：
- 从 `config.DATA_DIR/nodes.json` 读取完整 JSON
- 用请求体中的字段覆盖 `project` 对象
- 回写文件，返回更新后的完整 JSON
- 复用 `_load_nodes` / `_save_nodes` 类似的文件读写逻辑（可在 `core/node_api.py` 中新增通用 JSON 工具函数 `load_full_project()` / `save_full_project(data)`）

注意：当前 nodes.json 存的是数组，需要一个单独的文件路径存整个 JSON（如 `config.DATA_DIR/full_data.json`），或者沿用现有的 nodes.json 格式。

**推荐方案：** 在项目目录新建 `core/data_store.py`，管理整个 project.json 文件的读写：
- 路径：`config.DATA_DIR/project.json`
- GET `/api/project` → 从 data_store 读取
- POST/PUT `/api/project` → 写入 data_store
- CRUD `/api/nodes/*` → 继续读 existing nodes.json（保持独立不影响）

或者更简单：**直接让 /api/project 读写同一个 data 目录下的 `full_state.json`**。

---

## Task 3: 属性面板前端扩展

### 3.1 `index.html` — 属性面板新增 section

在现有 `<button class="btn-delete">删除</button>` 之后、`<!-- 出线管理 -->` 之前插入以下 HTML：

```html
<!-- 信号角色（phase3-update） -->
<div id="function-section">
  <h4>信号角色</h4>
  <label>Function</label>
  <select id="prop-function">
    <option value="other" selected>其他</option>
    <option value="actuator_output">执行动作（DO）</option>
    <option value="status_feedback">状态反馈（DI）</option>
    <option value="safety_input">安全保护（DI）</option>
    <option value="operator_action">人工操作（DI）</option>
    <option value="alarm_output">报警指示（DO）</option>
  </select>
</div>

<!-- 执行机构（phase3-update） -->
<div id="executor-section" style="display:none;">
  <h4>执行机构</h4>

  <label>类型</label>
  <select id="exec-type">
    <option value="">（未选择）</option>
    <option value="cylinder">气缸</option>
    <option value="servo">伺服</option>
    <option value="conveyor">输送机</option>
    <option value="valve">阀</option>
    <option value="indicator">指示灯</option>
    <option value="emergency_stop">急停</option>
    <option value="温控表">温控表</option>
    <option value="气压表">气压表</option>
    <option value="光电传感器">光电传感器</option>
    <option value="其他">其他（自定义）</option>
  </select>

  <label id="exec-type-custom-label" style="display:none;">自定义类型</label>
  <input type="text" id="exec-type-custom" style="display:none;" placeholder="输入器件类型名称" />

  <label>型号</label>
  <input type="text" id="exec-model" placeholder="如 SMC CXSP20-xx" />

  <label id="exec-params-label" style="display:none;">参数</label>
  <div id="exec-params-container" style="display:none;"></div>

  <label id="exec-control-mode-label" style="display:none;">控制模式</label>
  <select id="exec-control-mode" style="display:none;">
    <option value="">（不适用）</option>
    <option value="单电控">单电控</option>
    <option value="双电控">双电控</option>
    <option value="脉冲控制">脉冲控制</option>
    <option value="继电器输出">继电器输出</option>
    <option value="其他">其他</option>
  </select>
</div>

<!-- 检测元件（phase3-update） -->
<div id="detection-section" style="display:none;">
  <h4>检测元件</h4>

  <label>检测方式</label>
  <select id="detect-type">
    <option value="">（未选择）</option>
    <option value="磁性开关">磁性开关</option>
    <option value="光电传感器">光电传感器</option>
    <option value="接近开关">接近开关</option>
    <option value="压力开关">压力开关</option>
    <option value="温度传感器">温度传感器</option>
    <option value="其他">其他（自定义）</option>
  </select>

  <label id="detect-type-custom-label" style="display:none;">自定义检测方式</label>
  <input type="text" id="detect-type-custom" style="display:none;" placeholder="输入检测方式名称" />

  <label>型号</label>
  <input type="text" id="detect-part-model" placeholder="如 SZY5-S1-A" />

  <label>信号别名</label>
  <input type="text" id="detect-signal-alias" placeholder="如 DS-B-下降" />

  <label>信号类型</label>
  <select id="detect-signal-type">
    <option value="" selected>（不限）</option>
    <option value="DI常开">DI 常开</option>
    <option value="DI常闭">DI 常闭</option>
    <option value="AI模拟量">AI 模拟量</option>
    <option value="DI脉冲">DI 脉冲</option>
    <option value="其他">其他</option>
  </select>
</div>
```

### 3.2 `style.css` — 新增 Section 样式

```css
/* === 属性面板 Section 共用样式 === */
.properties-panel h4 {
  /* 已有 h4 样式，保持一致 */
}

.section-group {
  margin-top: 14px;
  padding-top: 10px;
  border-top: 1px solid #3a3a3a;
}

.exec-param-row {
  display: flex;
  gap: 6px;
  margin-bottom: 4px;
}

.exec-param-row label {
  flex: 0 0 70px;
  margin-top: 0;
  margin-bottom: 0;
  line-height: 28px;
}

.exec-param-row input {
  flex: 1;
}

.btn-add-param {
  background: #3a3a3a;
  color: #9d9d9d;
  font-size: 11px;
  padding: 4px 8px;
  width: auto;
  margin-top: 6px;
}
```

---

## Task 4: 前端 JS 交互逻辑

### 4.1 `editor.js` — executor/detection 动态显示

新增全局常量映射（与 SCHEMA.md 对齐，但不做硬校验）：

```javascript
// executor.parameters 按类型的必含字段参考
const EXECUTOR_PARAM_FIELDS = {
  cylinder: ["stroke_mm", "bore_mm"],
  servo: ["distance_mm", "speed_mms", "encoder_ppr"],
  conveyor: ["speed_mms", "width_mm"],
  valve: ["port_count", "voltage"],
  indicator: ["color", "voltage"],
  emergency_stop: ["contacts", "wiring"]
};

// executor 类型的中文显示名
const EXECUTOR_TYPE_TEXTS = {
  cylinder: "气缸", servo: "伺服", conveyor: "输送机",
  valve: "阀", indicator: "指示灯", emergency_stop: "急停",
  "温控表": "温控表", "气压表": "气压表",
  "光电传感器": "光电传感器", other: "其他"
};

// detection 类型的中文显示名
const DETECTION_TYPE_TEXTS = {
  "磁性开关": "磁性开关", "光电传感器": "光电传感器",
  "接近开关": "接近开关", "压力开关": "压力开关",
  "温度传感器": "温度传感器", other: "其他"
};

// function 枚举值（与 schema.py 同步）
const FUNCTION_OPTIONS = [
  { value: "actuator_output", label: "执行动作（DO）" },
  { value: "status_feedback", label: "状态反馈（DI）" },
  { value: "safety_input", label: "安全保护（DI）" },
  { value: "operator_action", label: "人工操作（DI）" },
  { value: "alarm_output", label: "报警指示（DO）" },
  { value: "other", label: "其他" }
];
```

### 4.2 `refreshProperties()` — 读取节点数据填充面板

需要扩展这个函数，在现有 name/type/notes 填充后，加入：

```javascript
function refreshProperties() {
  // ... 现有 nameEl/typeEl/notesEl 逻辑不变 ...

  const n = findNode(selectedNodeId);
  if (!n) {
    // ... 隐藏所有 section ...
    return;
  }

  // 填充 function 字段
  const funcEl = document.getElementById("prop-function");
  if (funcEl && n.function) funcEl.value = n.function;

  // 显示 executor section（当 executor.type 有值或用户主动展开）
  const execSection = document.getElementById("executor-section");
  const exec = n.executor && typeof n.executor === "object" ? n.executor : {};
  if (exec.type || execSection) {
    execSection.style.display = "block";
    bindExecFields(n, exec);   // 见下
  }

  // 显示 detection section（当 detection 有值或用户主动展开）
  const detectSection = document.getElementById("detection-section");
  const det = n.detection && typeof n.detection === "object" ? n.detection : {};
  if (det.type || detectSection) {
    detectSection.style.display = "block";
    bindDetectFields(n, det);  // 见下
  }
}
```

### 4.3 `bindExecFields(n, exec)` — 执行机构字段双向绑定

```javascript
function bindExecFields(node, execData) {
  const typeEl = document.getElementById("exec-type");
  const customEl = document.getElementById("exec-type-custom");
  const customLabel = document.getElementById("exec-type-custom-label");
  const modelEl = document.getElementById("exec-model");
  const paramsContainer = document.getElementById("exec-params-container");
  const paramsLabel = document.getElementById("exec-params-label");
  const modeEl = document.getElementById("exec-control-mode");
  const modeLabel = document.getElementById("exec-control-mode-label");

  // 回填现有值
  if (typeEl) {
    const knownTypes = Object.keys(EXECUTOR_PARAM_FIELDS).concat(["温控表","气压表","光电传感器","other"]);
    if (knownTypes.includes(execData.type)) {
      typeEl.value = execData.type;
      hideCustomType();
    } else {
      typeEl.value = "其他";
      showCustomType(execData.type);
    }
  }
  if (modelEl) modelEl.value = execData.model || "";

  // 参数区域
  buildParamsUI(paramsContainer, paramsLabel, execData.parameters || {}, execData.type || "");

  // 控制模式
  if (modeEl) modeEl.value = execData.control_mode || "";
  if (modeLabel) modeLabel.style.display = execData.control_mode ? "block" : "none";

  // 监听 type 变化 → 动态生成参数行 + 显示/隐藏 custom
  if (typeEl) {
    typeEl.addEventListener("change", function () {
      if (typeEl.value === "其他") {
        showCustomType("");
      } else {
        hideCustomType();
        buildParamsUI(paramsContainer, paramsLabel, {}, typeEl.value);
        modeLabel.style.display = ["cylinder", "servo", "valve"].includes(typeEl.value) ? "block" : "none";
      }
    });
  }

  // 监听输入 → 实时写入 node.executor 对象
  function syncExecFromUI() {
    let t = typeEl.value;
    if (t === "其他") t = (customEl.value || "").trim();
    node.executor = {
      type: t || "",
      model: (modelEl.value || "").trim(),
      parameters: collectParams(paramsContainer),
      control_mode: (modeEl.value || "").trim()
    };
    render();
  }

  if (modelEl) modelEl.addEventListener("input", syncExecFromUI);
  if (modeEl) modeEl.addEventListener("change", syncExecFromUI);
  // params 容器的子元素也需要监听（后续 buildParamsUI 里注册）

  // custom type 输入框
  if (customEl) {
    customEl.addEventListener("input", function () {
      node.executor = { ...node.executor, type: customEl.value.trim() };
      render();
    });
  }
}
```

### 4.4 `buildParamsUI(container, label, currentParams, type)` — 动态参数表单

```javascript
function buildParamsUI(container, label, currentParams, type) {
  container.innerHTML = "";
  if (!EXECUTOR_PARAM_FIELDS[type]) {
    // 未知类型：给一个自由文本参数框
    label.style.display = "block";
    const row = document.createElement("div");
    row.className = "exec-param-row";
    row.innerHTML = '<label>参数</label><input type="text" class="free-param-key" placeholder="参数名" /><input type="text" class="free-param-val" placeholder="参数值" />';
    container.appendChild(row);
    return;
  }
  label.style.display = "block";
  EXECUTOR_PARAM_FIELDS[type].forEach(function (key) {
    const row = document.createElement("div");
    row.className = "exec-param-row";
    const lbl = document.createElement("label");
    lbl.textContent = PARAM_KEY_LABELS[key] || key;
    const inp = document.createElement("input");
    inp.type = "number";
    inp.placeholder = key;
    inp.value = currentParams[key] !== undefined ? currentParams[key] : "";
    inp.setAttribute("data-param-key", key);
    inp.addEventListener("input", function () { syncParamToNode(); });
    row.appendChild(lbl);
    row.appendChild(inp);
    container.appendChild(row);
  });
  // 添加"+"按钮供用户加额外参数
  const addBtn = document.createElement("button");
  addBtn.className = "btn-add-param";
  addBtn.textContent = "+ 添加参数";
  addBtn.addEventListener("click", function () {
    const row = document.createElement("div");
    row.className = "exec-param-row";
    row.innerHTML = '<label class="custom-param-label">自定义</label><input type="text" class="custom-param-key" placeholder="参数名" /><input type="text" class="custom-param-val" placeholder="值" />';
    container.appendChild(row);
    row.querySelector(".custom-param-key").addEventListener("input", syncParamToNode);
    row.querySelector(".custom-param-val").addEventListener("input", syncParamToNode);
  });
  container.appendChild(addBtn);
}

const PARAM_KEY_LABELS = {
  stroke_mm: "行程(mm)", bore_mm: "缸径(mm)",
  distance_mm: "距离(mm)", speed_mms: "速度(mm/s)", encoder_ppr: "分辨率(ppr)",
  width_mm: "宽度(mm)", port_count: "位数", voltage: "电压",
  color: "颜色", contacts: "触点数", wiring: "接线方式"
};

function syncParamToNode() {
  if (!selectedNodeId) return;
  const n = findNode(selectedNodeId);
  if (!n) return;
  const exec = n.executor && typeof n.executor === "object" ? n.executor : {};
  exec.parameters = collectParams(document.getElementById("exec-params-container"));
  n.executor = exec;
}

function collectParams(container) {
  if (!container) return {};
  const result = {};
  container.querySelectorAll('input[data-param-key]').forEach(function (inp) {
    const key = inp.getAttribute("data-param-key");
    const val = inp.value;
    if (val !== "") result[key] = parseFloat(val) || 0;
  });
  // 自定义参数
  container.querySelectorAll('.custom-param-key').forEach(function (keyInp, i) {
    const key = keyInp.value.trim();
    const val = keyInp.parentElement.querySelector('.custom-param-val').value.trim();
    if (key && val) result[key] = val;
  });
  return result;
}
```

### 4.5 `bindDetectFields(node, detData)` — 检测元件字段绑定

类似 `bindExecFields` 的模式：回填 → 事件监听 → 同步回 node.detection。

```javascript
function bindDetectFields(node, detData) {
  const typeEl = document.getElementById("detect-type");
  const customEl = document.getElementById("detect-type-custom");
  const modelEl = document.getElementById("detect-part-model");
  const aliasEl = document.getElementById("detect-signal-alias");
  const sigTypeEl = document.getElementById("detect-signal-type");

  // 回填
  if (typeEl) {
    const knownTypes = Object.keys(DETECTION_TYPE_TEXTS);
    if (knownTypes.includes(detData.type)) {
      typeEl.value = detData.type;
    } else {
      typeEl.value = "其他";
      if (customEl) { customEl.style.display = "block"; customEl.value = detData.type || ""; }
      if (document.getElementById("detect-type-custom-label")) document.getElementById("detect-type-custom-label").style.display = "block";
    }
  }
  if (modelEl) modelEl.value = detData.part_model || "";
  if (aliasEl) aliasEl.value = detData.signal_alias || "";
  if (sigTypeEl) sigTypeEl.value = detData.signal_type || "";

  // 同步回 node
  function syncDetect() {
    let t = typeEl.value;
    if (t === "其他") t = (customEl ? (customEl.value || "").trim() : "");
    node.detection = {
      type: t || "",
      part_model: (modelEl.value || "").trim(),
      signal_alias: (aliasEl.value || "").trim(),
      signal_type: (sigTypeEl.value || "").trim()
    };
    render();
  }

  if (typeEl) typeEl.addEventListener("change", function () {
    if (typeEl.value === "其他") {
      if (customEl) customEl.style.display = "block";
      if (document.getElementById("detect-type-custom-label")) document.getElementById("detect-type-custom-label").style.display = "block";
    } else {
      if (customEl) customEl.style.display = "none";
      if (document.getElementById("detect-type-custom-label")) document.getElementById("detect-type-custom-label").style.display = "none";
    }
    syncDetect();
  });
  if (modelEl) modelEl.addEventListener("input", syncDetect);
  if (aliasEl) aliasEl.addEventListener("input", syncDetect);
  if (sigTypeEl) sigTypeEl.addEventListener("change", syncDetect);
  if (customEl) customEl.addEventListener("input", syncDetect);
}
```

### 4.6 扩展 `refreshFlowSection()` — 无选中时也隐藏新 section

确保当 `!n`（无选中节点）时，executor-section / detection-section / function-section 都隐藏。

### 4.7 扩展 `saveNode()` — 携带新字段

```javascript
async function saveNode() {
  const n = findNode(selectedNodeId);
  if (!n) return;
  try {
    const body = {
      name: n.name,
      type: n.type,
      notes: n.notes || "",
      function: n.function || "other",
      executor: n.executor && typeof n.executor === "object" ? n.executor : {},
      detection: n.detection && typeof n.detection === "object" ? n.detection : {}
    };
    const res = await fetch("/api/nodes/" + n.node_id, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const saved = await res.json();
    // 回填服务端确认的值
    n.function = saved.function || "other";
    n.executor = saved.executor || {};
    n.detection = saved.detection || {};
    render();
    setStatus("已保存节点 #" + n.node_id);
  } catch (err) {
    setStatus("保存失败：" + err.message);
  }
}
```

### 4.8 扩展 `debouncedSync()` — 防抖同步也携带新字段

```javascript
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
          name: n.name, type: n.type, notes: n.notes || "",
          function: n.function || "other",
          executor: n.executor || {},
          detection: n.detection || {}
        })
      });
      if (res.ok) setStatus("节点 #" + nodeId + " 已同步到服务器");
    } catch (err) { /* silent */ }
  }, 500);
}
```

### 4.9 `function` 字段 —— 每次 change 立即写回 node.function

```javascript
function bindFunctionField() {
  const el = document.getElementById("prop-function");
  if (!el) return;
  el.addEventListener("change", function () {
    const n = findNode(selectedNodeId);
    if (!n) return;
    n.function = el.value;
    render();
  });
}
```

### 4.10 项目信息区 — Header 下方新增表单

```html
<!-- index.html: header 下方插入 -->
<div id="project-info-bar" class="project-info-bar">
  <label>项目名称</label>
  <input type="text" id="proj-name" placeholder="项目名称" />
  <label>设备名称</label>
  <input type="text" id="proj-equipment" placeholder="设备名称" />
  <label>描述</label>
  <input type="text" id="proj-desc" placeholder="设备描述（可选）" />
  <button class="btn-save-proj" onclick="saveProject()">保存项目</button>
</div>
```

对应 CSS（`.project-info-bar`）：灰色底条，flex 横向排列，max-width 合理限制。

JS 实现：
- `loadProjectInfo()` → GET `/api/project` → 回填表单
- `saveProject()` → PUT `/api/project` → 发送 `{project: {name, equipment_name, description}}`
- 各 input 的 `input` 事件触发 debounce save

### 4.11 `init()` 启动流程补充

在现有的 `init()` 函数末尾追加：
- `bindFunctionField()`
- `loadProjectInfo()`
- （如果有项目信息区的 debounce 绑定）

### 4.12 `loadNodes()` 加载时也要回填 function 字段

当前 loadNodes 映射中缺少 `function` 字段，需补充：
```javascript
function_: (n.function && typeof n.function === "string") ? n.function : "other",
```

---

## Task 5: 验证清单

完成后逐一确认：

- [ ] `python app.py` 正常启动，不报错
- [ ] 浏览器打开 http://localhost:5000
- [ ] 拖入一个 cylinder 节点 → 属性面板看到 executor-section → 选类型→参数自动出现→填写 model → 点保存 → PUT 成功
- [ ] 在同一节点上填 detection 区域 → signal_alias 等字段写入 → GET 验证 JSON 中 `executor` 和 `detection` 字段非空
- [ ] 切换 function 下拉 → JSON 中 `function` 字段正确更新
- [ ] Header 下方项目信息区 → 填写后保存 → GET `/api/project` 返回带 project 对象的 JSON
- [ ] 刷新页面 → 项目信息和节点数据都持久化存在
- [ ] 拖入一个已知类型（servo）和一个自定义类型（如"门窗开关"）→ 都能正确保存
- [ ] 连线/拖拽/删除等基本功能不受影响
- [ ] 浏览器控制台无报错

---

## 注意事项

1. **零新依赖**：只用原生 HTML/CSS/JS，不引入任何第三方库
2. **不破坏现有逻辑**：拖拽/连线/渲染完全不动，只在属性面板内增 section
3. **executor.type / detection.type 是开放字符串**：常见值用下拉选，但用户可通过"其他"+自由文本添加任意类型
4. **参数字段**：已知类型有预定义参数行（数字输入），也可通过"+"按钮自由添加键值对
5. **字体**：中文字体统一用系统默认（已是 Microsoft YaHei/PingFang SC）
6. **编码**：UTF-8，中文字符正常传输
7. **备份约定**：同一文件最多保留一个 .bak
8. **Git 工作流**：每个 Task 结束后 commit → push → 通知用户发 PR

---

## 关键设计决策记录

| 决策 | 理由 |
|------|------|
| executor.type 用下拉+自由文本"其他" | 常用类型快速选，新类型随时扩 |
| 参数预定义+可自由添加 | 减少打字量同时支持扩展 |
| function 字段固定枚举 | 下游 Agent 确定性理解信号角色 |
| saveNode 一次性 PUT 全部字段 | 避免多次网络请求；前端是单一数据源 |
| 项目信息放 header 下方独立栏 | 不影响三栏主布局，全局可见 |
| 不写复杂的状态机 | 属性面板 → node 内存对象 → PUT API 直链 |
