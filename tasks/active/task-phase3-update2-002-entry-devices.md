# Task: phase3-update2-002 — 前置条件器件录入（批次 B）

## 基本信息

| 字段 | 内容 |
|------|------|
| **task_id** | `phase3-update2-002` |
| **title** | 前置条件器件录入（批次 B） |
| **status** | `ASSIGNED` |
| **assigned_to** | WorkBuddy |
| **created_by** | WorkBuddy（用户确认后起草） |
| **approved_by** | Lin Pengfei（2026-10-06 对话确认） |
| **depends_on** | `phase3-update2-001` |
| **created_at** | 2026-10-06 |
| **批次** | B（新增可选字段，向后兼容） |

## 背景

`phase3-update` / `phase3-update2-001` 解决了「节点承载什么器件」，但有一类条件始终没有入口：

> 「温度到达」「气压到达」「袋库检测有袋」这类**前置条件**，它们不是一步动作、往往不画成流程节点，但确实是控制回路的一部分，并且**会实打实占用 IO 点**。

现状：这类条件只能写进 `flow.entry_condition` 的纯文本里。文本 Agent 解析不了 —— 它只能看到一句中文，不知道这需要 1 个 DI 还是 1 个 AI，也不知道器件是什么。

## 目标

1. 在「流程控制」区域的「进入条件」旁，增加**前置条件器件**录入：一个节点可以挂 N 个条件器件，每个记录器件类型 / 型号 / 信号别名 / 信号类型。
2. 数据落到 `node.flow.entry_devices[]`（新增可选字段），**不改动任何既有字段**。
3. `entry_devices` 的**字段与 `detection` 完全同形**，且语义上恒为**输入侧**（DI / AI）—— 条件就是"等信号到来"，不可能是 DO。这样 Agent 可以复用同一套 IO 推导逻辑，不需要为条件器件单独写规则。

## 需要读取的文件

| 文件 | 用途 |
|------|------|
| `core/schema.py` | `Flow` dataclass（86-97 行）——新增 `entry_devices` 字段 |
| `core/node_api.py` | `_OPTIONAL_FIELDS` / `_NESTED_FIELDS`（22-24 行）——确认 `flow` 的浅合并已能承载新字段 |
| `static/js/editor.js` | `ensureFlow()`（517-528）、`refreshFlowSection()`（553-600）、`bindFlowBindings()`（659-728） |
| `templates/index.html` | `#flow-section`（180-213 行） |
| `docs/SCHEMA.md` | §2 `flow` 字段定义（104-110 行）——**本批次不改文档**，改动集中在批次 C 一次性同步 |
| `docs/PHASE4-INTEGRATION.md` | §2.5 / §七 ——理解 Agent 侧怎么用 entry_condition |

## 产出物

```
core/schema.py          ← 修改：Flow 增加 entry_devices 字段 + EntryDevice 结构
templates/index.html    ← 修改：#flow-section 内增加条件器件录入区 + 类型候选 datalist
static/js/editor.js     ← 修改：条件器件列表的渲染 / 增删 / 写回 / 防抖同步
static/css/style.css    ← 修改：追加新样式（只追加，不改已有规则）
```

**绝对不改动**：`core/node_api.py`（`flow` 已在 `_OPTIONAL_FIELDS` + `_NESTED_FIELDS`，浅合并天然支持新增子字段，**预计零改动**）、`core/data_store.py`、`app.py`、`core/device_api.py`（尚不存在）、`static/js/svg-render.js`、`docs/*.md`、`data/`。

## 关键设计

### 一、数据结构

```json
"flow": {
  "entry_condition": "温度到达 & 气压到达",
  "entry_devices": [
    { "type": "温控表", "part_model": "E5CC-QX2ASM", "signal_alias": "TEMP_OK", "signal_type": "DI常开" },
    { "type": "气压表", "part_model": "ISE30A",      "signal_alias": "AIR_OK",  "signal_type": "DI常开" }
  ],
  "on_success_next_step": null,
  "on_fail_action": "alarm_stop",
  "on_fail_next_step": null,
  "timeout_ms": 5000
}
```

- 字段集与 `detection` 一致（`type` / `part_model` / `signal_alias` / `signal_type`），便于 Agent 复用解析逻辑
- 默认值 `[]`；旧数据缺失该字段时前端按空数组处理，**不写回、不报错**
- 语义：**恒为输入侧**（DI / AI），Agent 统计输入点数时应把这些一并计入

### 二、显示位置与范围

放在 `#flow-section` 内的「进入条件」输入框下方，与流程控制同区。

**所有节点类型都显示**（含 `merge` / `branch` / `end`）：`flow` 描述的是「怎么进入这一步」，与「这一步承载什么器件」是两回事。批次 A 隐藏的是 `信号角色 / 执行机构 / 检测元件` 三块，不含流程控制区，两个判断互不冲突。

### 三、类型候选

条件器件类型用普通文本输入 + `datalist` 候选（不是 `select + 自定义文本 + 登记按钮`）。

理由：条件器件是**自由列表**，每一行都塞一套「下拉 + 自定义框 + 登记按钮」会把面板撑爆；`datalist` 一个输入框同时支持「从候选中选」和「直接打字」，天然开放、无需哨兵值。这是刻意的差异，不是遗漏。

### 四、列表编辑的交互底线

- 输入时**只改内存模型、不整表重建**（否则每敲一个字光标就跳走）
- 增 / 删行才重建列表
- 统一走已有的 `debouncedFlowSync()`（500ms 防抖 PUT），不新增同步通道
- `ensureFlow()` 必须把 `entry_devices` 纳入字段集，否则每次刷新面板都会把它丢掉

## 约束条件

1. **不改任何既有字段** —— 只新增 `flow.entry_devices`
2. **不改文档** —— `docs/SCHEMA.md` / `docs/PHASE4-INTEGRATION.md` 的同步放在批次 C 一次性做，避免两份文档描述不一致
3. **零后端改动**（除非自检证明 `flow` 浅合并承载不了数组，届时在 notes 中说明）
4. **不重写既有交互** —— 拖拽 / 连线 / BOM / 保存 / 删除 / 键盘 / 缩放一律不动
5. **只追加 CSS** —— 不修改已有选择器规则
6. **保持暗色主题一致** —— 沿用 `#2a2a2a` / `#3a3a3a` / `#e6e6e6` / `#007aff`
7. **自检前先 `netstat` 查 5000 端口**（Issue 002），端口被项目自身实例占用则复用
8. **自检产生的临时数据要还原**（Issue 005），用系统临时目录做备份、不进工作区（Issue 001）

## 自检清单

**A. 增删改与落库**

- [ ] step 节点 →「流程控制」区出现「前置条件器件」与「+ 添加条件器件」按钮
- [ ] 点「添加」→ 出现一行（类型 / 型号 / 信号别名 / 信号类型）
- [ ] 连续添加 2 行 → 各自独立，互不串值
- [ ] 填完 → `GET /api/nodes/<id>` 的 `flow.entry_devices` 数组内容一致（字段逐个核对）
- [ ] 删除第 1 行 → 剩下那行的值正确前移，落库结果同步更新
- [ ] 类型输入框有候选（datalist 生效）且允许输入候选之外的任意值

**B. 兼容与不丢数据**

- [ ] 旧节点（无 `entry_devices` 字段）打开面板不报错、不写坏数据
- [ ] 填好条件器件后改动「进入条件」文本 / 失败动作 / 超时 → `entry_devices` 不被清空
- [ ] 选中另一个节点再选回来 → 条件器件原样回显
- [ ] 刷新页面（重新加载节点）→ 条件器件仍在

**C. 范围与回归**

- [ ] `merge` / `branch` / `end` 节点同样显示条件器件区（与流程控制区一致）
- [ ] 批次 A 的三块显示规则不受影响（`actuator_output` 只显示执行机构区等）
- [ ] 拖拽新建 / 连线 / 保存 / 删除 / 缩放 / BOM 面板全部正常
- [ ] 控制台无新增 JS 报错；`python app.py` 启动无报错

任何一项失败，修复后重跑该项。

## 完成标准

```
tasks/done/task-phase3-update2-002-done.json
```

## 不在本批次范围

- 批次 C：`executors[]` / `detections[]` 多动作 + `devices[]` 器件实体化 + 系统设备轻量入口
- 条件器件与器件库的关联（`entry_devices[].device_id`）—— 属于批次 C「器件实体化」，届时一并加
- `docs/` 文档同步 —— 批次 C 统一处理
