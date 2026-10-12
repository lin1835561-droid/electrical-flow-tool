# Task: phase3-update2-001 — 属性面板按角色智能筛选（批次 A）

## 基本信息

| 字段 | 内容 |
|------|------|
| **task_id** | `phase3-update2-001` |
| **title** | 属性面板按角色智能筛选（批次 A） |
| **status** | `ASSIGNED` |
| **assigned_to** | WorkBuddy |
| **created_by** | WorkBuddy（用户确认后起草） |
| **approved_by** | Lin Pengfei（2026-10-06 对话确认） |
| **depends_on** | `phase3-update` |
| **created_at** | 2026-10-06 |
| **批次** | A（纯前端，不动 Schema 契约） |

## 背景

`phase3-update` 把「信号角色 / 执行机构 / 检测元件」三块录入了属性面板，但实现为**选中节点即三块全展开**（`editor.js::refreshSignalSections()` 里三个 `showEl(..., true)` 写死）。

带来两个问题：

1. **一张万能表格套所有场景** —— 「取袋气缸下降」和「温度到达」这两个含义完全不同的步骤，看到的表单一模一样，大量字段与当前步骤无关。
2. **流程结构节点被当成器件节点** —— `merge` / `branch` / `end` 这三种纯逻辑节点根本没有物理器件，却同样显示三块录入区。

## 目标

1. **按角色决定显示哪些录入区。** 选中节点后，属性面板只展示与该节点实际角色相关的录入区。判断依据有两个维度，同时生效：
   - **SFC 节点类型 `type`**：`merge` / `branch` / `end` 是纯流程结构节点，不承载物理器件 → 不显示器件录入区，并在面板上给出说明文字，让用户明白"不是界面坏了，是这类节点本来就没有这些字段"。
   - **信号角色 `function`**（仅 `step` 节点）：产生 DO 的角色 → 执行机构区；消耗 DI 的角色 → 检测元件区；安全保护 → 简化版检测元件；人工操作 → 不显示器件区；`other` / 未选 → 全显示兜底。
2. **隐藏 ≠ 清空（硬要求）。** 因角色变化被隐藏的录入区，其已录数据必须原样保留在节点数据里、并照常提交后端。**且只要某区已有数据，该区就继续显示** —— 不能出现"用户切了一下下拉，之前填的东西就不见了"。
3. **DO / DI 一眼可辨。** 属性面板上要能立刻看出当前这一步是"产生输出"还是"消耗输入"，不必去读 `function` 下拉里的文字。
4. **自定义器件类型可登记。** 执行机构 / 检测方式下拉里，用户通过「其他（自定义）」输入的新名称，要有一个明确入口登记为常驻候选项，下次直接可选，不用重复手打。

## 需要读取的文件

| 文件 | 用途 |
|------|------|
| `static/js/editor.js` | `refreshSignalSections()`（约 1046-1071 行）、`bindSignalFields()`（约 1324+）、`bindProperties()`（约 1598-1617）、常量区 `EXECUTOR_EXTRA_TYPES`(970) / `DETECTION_NAMED_TYPES`(972) / `CUSTOM_TYPE_VALUE`(974) |
| `templates/index.html` | 属性面板结构（约 47-170 行），三个 section 的现有 DOM |
| `static/css/style.css` | 718 行之后是 `phase3-update` 追加的 section 样式；新样式追加到文件末尾 |
| `docs/PHASE4-INTEGRATION.md` §2.4 | `function` 的 IO 语义（DO/DI 判定的依据来源） |

## 产出物

```
templates/index.html     ← 修改：section 结构 + 结构节点说明 + 登记按钮
static/js/editor.js      ← 修改：显示规则 / DO-DI 标识 / 自定义类型登记
static/css/style.css     ← 修改：追加新样式（只追加，不改已有规则）
```

**绝对不改动**：任何 Python 后端文件（`app.py`、`core/*`、`config.py`）、`data/` 目录、`docs/*.md`、`core/schema.py`（本批次不涉及契约）、`static/js/svg-render.js`（画布渲染保持原样，便于回归定位）。

## 关键设计

### 一、显示规则

`type === "step"` 时按 `function` 判定；`merge` / `branch` / `end` 一律不显示三块。

| function | 信号角色区 | 执行机构区 | 检测元件区 | 检测元件细化 |
|---|---|---|---|---|
| `actuator_output` | ✅ | ✅ | 有数据才显示 | 完整 |
| `status_feedback` | ✅ | 有数据才显示 | ✅ | 完整（信号别名 + 信号类型） |
| `safety_input` | ✅ | 有数据才显示 | ✅ | 简化：隐藏「信号别名」行，保留型号与信号类型 |
| `operator_action` | ✅ | 有数据才显示 | 有数据才显示 | 完整 |
| `alarm_output` | ✅ | ✅ | 有数据才显示 | 完整 |
| `other` / 未选 | ✅ | ✅ | ✅ | 完整 |

**兜底优先级**：`该区已有数据` > `function 推荐`。

### 二、"已有数据"的判定

- 执行机构区有数据：`type` / `model` / `control_mode` 任一非空，或 `parameters` 为非空对象
- 检测元件区有数据：`type` / `part_model` / `signal_alias` / `signal_type` 任一非空

### 三、自定义类型登记

- 存储位置：浏览器 `localStorage`，key 带项目前缀避免与其他页面互相污染
- 理由：纯前端、零后端改动、不触碰 Schema 契约；跨设备共享需求不在本批次范围
- 行为：登记后立即出现在下拉中并处于选中态；重复登记不产生重复项；与内置具名类型去重

## 约束条件

1. **纯前端** —— 不修改任何后端代码，不改 Schema，不改 `docs/`
2. **隐藏不等于清空** —— 任何情况下不得因显示逻辑丢弃或清空节点数据
3. **不重写既有交互** —— 拖拽 / 连线 / BOM / 保存 / 删除 / 键盘 / 缩放一律不动
4. **不碰 `svg-render.js`** —— 画布渲染保持原样（节点上的 DO/DI 角标留待后续批次）
5. **只追加 CSS** —— 不修改已有选择器规则
6. **保持暗色主题一致** —— 新增元素沿用现有配色（`#2a2a2a` / `#3a3a3a` / `#e6e6e6` / `#007aff`）
7. **自检前先 `netstat` 查 5000 端口**（COLLABORATION-ISSUES Issue 002），端口被项目自身实例占用则复用，不 taskkill 他人进程
8. **自检产生的临时数据要还原**（COLLABORATION-ISSUES Issue 005）

## 自检清单

必须逐项通过，不能跳过：

**A. 显示规则**

- [ ] `step` + `actuator_output` → 出现执行机构区，不出现检测元件区
- [ ] `step` + `status_feedback` → 出现检测元件区，不出现执行机构区
- [ ] `step` + `safety_input` → 检测元件区出现且为简化版（无「信号别名」）
- [ ] `step` + `operator_action` → 既无执行机构区、也无检测元件区
- [ ] `step` + `alarm_output` → 出现执行机构区
- [ ] `step` + `other`（或未选）→ 三区全部出现
- [ ] `type` 改成 `merge` / `branch` / `end` → 三个器件区均不出现，且面板有说明文字

**B. 隐藏不清空（关键回归）**

- [ ] 某 step 填好气缸（含参数）→ 把 `function` 改成 `operator_action` → 执行机构区**仍在显示**、值完好
- [ ] 执行机构区本无数据时，切到不推荐它的 function → 该区隐藏；再切回来数据未受影响
- [ ] 上述操作后 `GET /api/nodes/<id>` 的 `executor` 与切换前逐字段一致（数字仍是数字，不是字符串）

**C. DO / DI 标识**

- [ ] 选 `actuator_output` → 面板出现明确的"产生输出 / DO"标识
- [ ] 选 `status_feedback` → 面板出现明确的"消耗输入 / DI"标识
- [ ] 切换 `function` 时标识实时更新，不需要重新点选节点

**D. 自定义类型登记**

- [ ] 执行机构输入自定义类型 → 点登记 → 该名称出现在下拉中并处于选中态
- [ ] 检测方式同样可用
- [ ] 刷新页面后，登记过的名称仍在下拉中
- [ ] 重复登记同一名称，下拉不出现重复项
- [ ] 内置具名类型（如 `cylinder` / `磁性开关`）不会被登记成重复项

**E. 回归**

- [ ] 拖拽新建节点、连线、保存、删除、缩放、键盘快捷键全部正常
- [ ] BOM 面板打开与导出正常
- [ ] 控制台无新增 JS 报错
- [ ] `python app.py` 启动无报错

任何一项失败，修复后重跑该项，不要报告"通过了"。

## 完成标准

全部自检项通过后，写入结果报告：

```
tasks/done/task-phase3-update2-001-done.json
```

然后通知 Manager 验收。

## 不在本批次范围

- 批次 B：`flow.entry_devices[]` 前置条件器件录入
- 批次 C：`executor` → `executors[]` 多动作 + 器件实体化（需先出合并设计方案）
- 画布节点上的 DO/DI 角标（需动 `svg-render.js`，留待后续统一处理）
