# Task: phase3-update2-003 — 单节点多动作 + 器件实体化（批次 C）

## 基本信息

| 字段 | 内容 |
|------|------|
| **task_id** | `phase3-update2-003` |
| **title** | 单节点多动作 + 器件实体化（批次 C） |
| **status** | `ASSIGNED` |
| **assigned_to** | WorkBuddy |
| **created_by** | WorkBuddy（用户确认后起草） |
| **approved_by** | Lin Pengfei（2026-10-06 对话确认「executor 改数组」「同步改 SCHEMA.md + PHASE4-INTEGRATION.md」「外围设备由 Agent 补 + 给 HMI/PLC/温控表 轻量入口」） |
| **depends_on** | `phase3-update2-002` |
| **created_at** | 2026-10-06 |
| **批次** | C（动契约：需先出合并设计方案） |
| **设计方案** | `docs/DESIGN-executors-devices.md`（本任务的依据，实施中如与代码冲突以设计文档为准并回报） |

## 背景

见 `docs/DESIGN-executors-devices.md` 第一节。两句话：

1. `executor` 是单个对象 → 表达不了「吸真空 **+** 加热」这种**同一个流程点上的并行动作**，用户只能拆节点，等于伪造出先后关系。
2. 同一个物理器件（如「取袋气缸」）跨多步被反复抄写参数 → 数据可能自相矛盾，Agent 只能靠名字文本猜它们是不是同一个东西。

## 目标

1. `node.executor` → `node.executors[]`；`node.detection` → `node.detections[]`（双侧对称）
2. 新增顶层 `devices[]` 器件库；节点用 `device_id` **引用**器件
3. 新增 `/api/devices` CRUD + 「器件库」面板，兼作 **HMI / PLC / 温控表** 的轻量录入入口
4. **兼容镜像** `executor` / `detection` 由后端自动维护，`schema_version` 1.0 → 1.1
5. 同步更新 `docs/SCHEMA.md` + `docs/PHASE4-INTEGRATION.md`（含 IO 统计口径变更与迁移规则）

## 需要读取的文件

| 文件 | 用途 |
|------|------|
| `docs/DESIGN-executors-devices.md` | **本任务的唯一设计依据** |
| `core/schema.py` | `Executor` / `Detection` / `Node` / `SCHEMA_VERSION` / `empty_project` |
| `core/node_api.py` | `_OPTIONAL_FIELDS` / `_NESTED_FIELDS` / `_make_node` / `update_node` / `_with_id` |
| `core/data_store.py` | `load_full_project` / `save_full_project` / `merge_project_fields` |
| `app.py` | 蓝图注册（照 `node_bp` 的样子） |
| `templates/index.html` | 属性面板器件区（88-169 行）、header、BOM 面板（作为新面板的样式参照） |
| `static/js/editor.js` | 954-1600 行的信号区逻辑、BOM 段（730-952）、`loadNodes` / `createNode` / `saveNode` / `debouncedSync` |
| `static/css/style.css` | 只追加 |

## 产出物

```
core/schema.py                    ← 修改：Device / executors / detections / 镜像 / 版本 1.1 / empty_project 加 devices
core/node_api.py                  ← 修改：数组读写 + 镜像维护 + 旧数据读时补齐
core/data_store.py                ← 修改：devices.json 读写 + /api/project 组装视图
core/device_api.py                ← 新建：/api/devices CRUD
app.py                            ← 修改：注册 device_bp
templates/index.html              ← 修改：器件卡片列表容器 + 器件库面板 + header 按钮
static/js/editor.js               ← 修改：列表编辑器 / 器件库 / BOM 改读器件库
static/css/style.css              ← 修改：追加样式
docs/SCHEMA.md                    ← 修改：v1.1 结构 + 迁移规则 + 版本管理
docs/PHASE4-INTEGRATION.md        ← 修改：IO 口径 / BOM 来源 / 器件库解读
tasks/done/task-phase3-update2-003-done.json
```

**不改动**：`static/js/svg-render.js`、`config.py`、`data/`（除自检临时数据，自检后还原）。

## 关键设计（摘要，细节见设计文档）

### 一、镜像规则

- 权威：`executors[]` / `detections[]`
- 镜像：`executor` = `executors[0]`（无则空对象），`detection` 同理，**后端自动写，前端不写不读**
- 读接口：旧节点（只有 `executor`、没有 `executors`）→ 现场补成单元素数组（纯内存，不回写磁盘）
- 写接口：`executors` 为数组 → 整体替换；只给 `executor`（对象）→ 视为用这一个替换整个列表；随后刷新镜像

### 二、器件库

- `data/devices.json`（数组），`/api/devices` GET/POST/PUT/DELETE，`device_id` = `DV-<递增>` 且一经分配不变
- `category`：`field`（现场器件）/ `system`（HMI、PLC、温控表这类真实存在但不画进流程的设备）
- **不做**：空开/接触器/变压器/转换开关/保险丝/继电器/端子 —— 这些是 hidden_components，由 Agent 按训练数据补
- 删除器件时：前端扫内存节点，把引用它的 `device_id` 置空（保留镜像值）并回写

### 三、`/api/project` 变成组装视图

`project` + `nodes`（读 nodes.json）+ `devices`（读 devices.json）+ `manual_additions`。
`data/project.json` **文件本身**仍只存元信息，不落 nodes/devices，避免同一份数据存两处。
`save_full_project()` 写文件前必须剔除 `nodes` / `devices` 这两个组装键。

### 四、前端

- 器件区由「固定单份表单」改为**卡片列表**（可增删），执行机构 / 检测元件同构
- 引用器件库的卡片：器件字段只读 + 一行摘要；未引用：现有内联编辑形态
- 器件库面板用**分组**展示 field / system
- 「已有数据」判定补充：**数组非空即算有数据**（否则删到剩一条再切 function 会整块藏起来）
- **列表重建陷阱（批次 B 踩过）**：`innerHTML` 清空时旧输入框会抛 `change`，必须用重建闸门 + `isConnected` 双保险挡掉，否则旧值会回写模型

### 五、BOM

前端 BOM 由「按 nodes 提取 + 型号去重」改为：**器件库（category=field）+ 器件库里标为 system 的 HMI/PLC/温控表 + 节点内联器件（device_id 为空但字段非空）**，`quantity` 直接取字段值。

## 约束条件

1. **兼容镜像必须真的可用** —— 自检要用「只读 `executor`」的方式验证 v1.0 解析路径
2. **旧数据不能坏** —— 现有 `data/nodes.json`（2 个节点、无 `executors`）读出来必须正常
3. **不重写既有交互** —— 拖拽 / 连线 / 保存 / 删除 / 键盘 / 缩放 / BOM 导出 / 项目信息区一律不动
4. **只追加 CSS** —— 不修改已有选择器规则
5. **保持暗色主题一致** —— 沿用 `#2a2a2a` / `#3a3a3a` / `#e6e6e6` / `#007aff`
6. **自检前先 `netstat` 查 5000 端口**（Issue 002），是本项目实例则复用
7. **自检产生的临时数据要还原**（Issue 005）：`data/nodes.json` 按字节还原；自检产生的 `data/devices.json` 删除
8. **备份到系统临时目录**，不新建/不覆盖既有 `.bak`（Issue 001）
9. **文档与代码同批交付** —— `SCHEMA.md` / `PHASE4-INTEGRATION.md` 必须与本批代码一致（Issue 003 的老问题不再留）

## 自检清单

**A. 后端契约**

- [ ] `POST /api/nodes` 返回的节点含 `executors: []` / `detections: []`，且 `executor` / `detection` 为镜像
- [ ] `PUT` 带 2 个 `executors` → 落库 2 个，且 `executor` 镜像 = 第 1 个
- [ ] `PUT` 只带 2 个 `detections` → 落库 2 个，`detection` 镜像 = 第 1 个
- [ ] 旧节点（只有 `executor` 对象）→ `GET` 返回里自动出现单元素 `executors`
- [ ] 旧写路径：`PUT {"executor": {...}}` → 变成单元素 `executors`
- [ ] 数字参数落库后仍是数字（不是字符串）
- [ ] `schema_version` = `1.1`

**B. 器件库 API**

- [ ] `POST /api/devices` → 201，自动分配 `DV-1`、`DV-2`…
- [ ] `GET/PUT/DELETE` 正常，`device_id` 不可改
- [ ] `GET /api/project` 的 `devices` 与 `/api/devices` 一致；`nodes` 是真实节点数组
- [ ] 保存项目信息后，`data/project.json` 文件里**不含** `nodes` / `devices`

**C. 前端多动作**

- [ ] 「添加动作」→ 出现第 2 张卡片；两张卡片互不串值
- [ ] 两张卡片都填完 → 落库 `executors` 长度 2，逐字段一致
- [ ] 删除第 1 张卡片 → 剩下的前移，落库同步（**批次 B 的旧值回写陷阱必须不再出现**）
- [ ] 执行机构 / 检测元件两处都可用

**D. 器件引用**

- [ ] 器件库面板新增「取袋气缸」→ 属性面板「引用器件」下拉里出现它
- [ ] 选中引用后：卡片显示只读摘要，落库的 `device_id` + `type` + `model` 都正确
- [ ] 两个节点引用同一器件 → 器件库里仍是 1 条（不是 2 条）
- [ ] 删除器件 → 引用它的节点 `device_id` 被置空、镜像值保留

**E. 系统设备轻量入口**

- [ ] 器件库新增 `category=system` 的 HMI / PLC / 温控表 → 面板分组里出现在「系统设备」组
- [ ] 系统设备在 BOM 里被计入（且不是靠去重猜）

**F. 回归**

- [ ] 批次 A 显示规则、批次 B `flow.entry_devices` 全部保持
- [ ] 拖拽新建 / 连线 / 保存 / 删除 / 缩放 / BOM 面板与 CSV 导出 / 项目信息区正常
- [ ] 控制台无新增 JS 报错（favicon 的 404 除外，属既有现象）
- [ ] `python app.py` 启动无报错

任何一项失败，修复后重跑该项。

## 完成标准

```
tasks/done/task-phase3-update2-003-done.json
```

## 不在本批次范围

- `manual_additions` 录入界面
- 隐藏元件（空开/接触器/变压器等）的录入 —— 明确由 Agent 补
- 器件库与 `parts.db` / 外部 Part 库对接
- 自定义类型（下拉候选）从 localStorage 迁到项目文件 —— 属后续一致性收敛
