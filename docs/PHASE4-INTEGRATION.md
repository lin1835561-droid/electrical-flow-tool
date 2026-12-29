# Phase 4 Agent — Phase 3 数据语义说明书

> 建立于: 2026-10-06
> 契约版本: **Schema v1.18**（2026-12-17：卡片显示 `#node_id`；伺服刹车不计点；温度检测记加热套数与单根功率，仍 1 DI；单独破真空阀 1 DO。要料见 §4.4。2026-12-18 的五条默认选型与五步闭环写在 §4.4、§4.5，不升版本。文件版本号写当前值）
> 说明：Phase 3（流程图编辑器）输出的 JSON 结构，和 Phase 4 Agent（选型推理/IO分配/BOM）之间的**数据契约**。读这份文档就能理解 Phase 3 产出的全部数据含义，不需要回看 Phase 3 的编辑历史。

---

## 一、整体数据结构

```json
{
  "schema_version": "1.18",
  "project": { ... },
  "devices": [ ... ],
  "nodes": [ ... ],
  "manual_additions": [ ... ]
}
```

Agent **只需关注 `project`、`devices` 和 `nodes`**。这是所有推理的输入来源。

| 字段 | 内容 | 用途 |
|------|------|------|
| `project` | 项目名称/设备名/描述 | 上下文信息 |
| `devices[]` | 器件库：**BOM 数量的权威来源** | |
| `nodes[]` | 流程建模中画出的每个节点 | **核心数据**，代表物理动作步骤 |
| `manual_additions[]` | 手动补充的非流程元件 | 辅助 IO 统计 |

---

## 二、节点数据逐字段解读

### 2.1 节点骨架

```json
{
  "node_id": 1,                       // 编辑器把这一号画成 #1。只显示，不要另存字段，也不要拿它改连线
  "name": "取袋气缸下降到位",
  "type": "step"
}
```

| 字段 | 类型 | 含义 |
|------|------|------|
| `node_id` | integer | 唯一编号，从 1 递增 |
| `name` | string | 动作名称 |
| `type` | enum | `step`（普通步）、`merge`（汇合：全部入线完成才继续）、`branch`（分支：每条出线同时开始）、`end`（结束）、`decision`（条件判断+重试计数，v1.4） |

**关键：** type = SFC 流程结构；节点是否对应物理器件，看 `executors[]` 是否有元素。

- `merge/branch/end` 不承载电气实体 — executors[] / detections[] 一定为空
- `decision` 通常有 `detections[]`（检测元件做判断依据），无 `executors[]`

#### ⛔ 必须忽略的字段：`canvas`（v1.4）

```json
"canvas": { "x": 300, "y": 150 }
```

这是**编辑器画布坐标**，唯一作用是让编辑器刷新 / 重新打开工程时把节点方块摆回原处。
它属于「画图界面状态」，不是电气契约：

- **不计入 IO / BOM 的任何统计**；
- **不得作为任何推导的依据**（如"y 更小 = 靠前"这类猜测）；
- 值为 `null` 表示该节点从未在画布上定位过（旧数据）。
- 下游任何读写节点的代码，遇到它一律跳过即可。

之所以放在工程文件里而不是浏览器里，是因为布局要跟着工程走（导出 / 导入 / 换电脑）。

### 2.2 executors[] — 执行机构

```json
"executors": [
  {
    "device_id": "",
    "type": "cylinder",
    "model": "CDQ2B32-20D",
    "parameters": {},
    "control_mode": "单电控"
  }
]
```

| 字段 | 类型 | 含义 |
|------|------|------|
| `device_id` | string | 引用 `devices[]`（空=内联器件，只属于这个节点） |
| `type` | string（开放扩展） | 器件类型：`cylinder`/`servo`/`electric_actuator`/`conveyor`/`valve`/`温控表`… |
| `model` | string | 型号 |
| `parameters` | object | 按类型不同的参数集 |
| `control_mode` | string | 控制模式（"单电控"/"双电控"/"脉冲控制"/"总线"等）。**保留，不删除** |
| `io_config` | object，可选 | v1.7。只给伺服 / 电动推杆用。气缸不要写这个键。字段表和三个例子见 §3.6 |

**对 Agent 的含义：**
- `type` 告诉 Agent "这一步用了什么硬件"。`electric_actuator` = 电动推杆（高速输入类）
- `model` 用于查 Part 库确认规格
- `parameters` 为可选的电气侧扩展参数（气缸留空 `{}`，机械尺寸由 Agent 按型号推断）
- `control_mode` 仍是旧的控制方式字符串。伺服没写 `io_config` 时，「脉冲控制」= 1 个高速 DO
- `io_config.control_bus`：伺服必须先是 `bus`（总线）或 `pulse`（脉冲），再看勾选
- **先按 §3.3 把同一台并成一组。** 气缸 / 阀每一台 1 个 DO。伺服和电动推杆按 §3.6 的勾选并集加总，不要再加这 1 个 DO。没关联的，每个动作各算一台

> **兼容镜像**：`executor`（单对象）= `executors[0]`。新代码请只读 `executors[]`。

### 2.3 detections[] — 检测元件

```json
"detections": [
  {
    "device_id": "",
    "type": "磁性开关",
    "part_model": "SZY5-S1-A",
    "signal_alias": "DS-B-下降",
    "signal_type": "DI常开"
  }
]
```

| 字段 | 类型 | 含义 |
|------|------|------|
| `device_id` | string | 引用 `devices[]` |
| `type` | string | 检测方式："磁性开关""光电传感器""压力开关"等 |
| `part_model` | string | 检测元件具体型号 |
| `signal_alias` | string | 信号别名，用于 IO 地址绑定命名 |
| `signal_type` | string | DI常开/DI常闭/AI模拟量/DI脉冲 |

**对 Agent 的含义：**
- **每多一个 detections[] 元素，就多一个 DI 输入点**
- `signal_type` 直接映射为 IO 方向

> **v1.2 变更**：actuator_output 节点的 executions[] 之外，detections[] 也可能有元素（配套状态反馈），不要忽略。

### 2.4 function — 信号角色标注

```json
"function": "actuator_output"
```

| 值 | 含义 | 典型场景 | IO方向 |
|------|------|---------|--------|
| `actuator_output` | 执行动作 → 产生 DO | 气缸伸缩、吸盘真空、伺服启动 | DO |
| `status_feedback` | 状态信号 → 消耗 DI | 到位检测、温度到达、气压到达 | DI |
| `safety_input` | 安全保护 → 消耗 DI | 门窗检测、急停按钮、过载保护 | DI |
| `alarm_output` | 报警指示 → 产生 DO | 蜂鸣器、指示灯 | DO |
| `other` | 以上都不是 | 自由文本扩展 | 需推断 |
| `operator_action` | HMI软触发 | **跳过** | 通过通讯给PLC，不消耗物理IO。Agent 遇到此类函数值的节点跳过 IO 计数。 |
| `alarm_notice` | 报警提示（v1.6） | **跳过** | 报警但**不接灯 / 蜂鸣器**，只是给 Agent 写程序的参考信息。与 `alarm_output` 的唯一区别就是**不占输出点**。Agent 统计 IO 时跳过此类节点。 |
| `status_feedback` | 条件判断（decision） | **跳过** | decision 节点的 detection 是判断依据，不是 IO 输出 — Agent 将其视为"前置条件信号"而非动作指令。

**对 Agent 的含义：**
- `function` 是最直接的 IO 推导线索 — DO signals vs DI signals
- Agent 优先信任 `function`，用 executor/detection 做辅助验证

> **v1.2 → v1.3 变更**：`operator_action` 已从枚举中恢复。语义为"HMI软件层使能信号 · 不占物理IO"。Agent 跳过对此类节点的 IO 计数即可。

### 2.5 flow — 流程衔接

```json
"flow": {
  "on_success_next_step": 5,
  "on_fail_action": "alarm_pause",
  "on_fail_next_step": 99,
  "duration_ms": null,
  "timeout_ms": 8000
}
```

| 字段 | 含义 |
|------|------|
| `on_success_next_step` | 成功后跳转的下一步节点 ID |
| `on_fail_action` | 失败处理方式：alarm_stop / alarm_pause / retry / ignore / rollback |
| `on_fail_next_step` | 失败处理后的目标节点 ID |
| `duration_ms` | **本步时长（v1.11，毫秒）** — 要做多久。时间到了这一步才算成功。`null` 或没有这个键 = 没有固定时长，仍按检测或条件完成。**不要从步骤名字里猜**（「取袋吸盘动作2S」不等于 2000，「延时0.5s」不等于 500，除非人在面板里填了） |
| `timeout_ms` | **超时（毫秒）** — 最多等多久。超过还没成功，就按 `on_fail_action` 报警。这不是要做多久。默认 5000 |
| `related_action_id` | **同一台设备的另一步** — 指向这台设备前面某一步的节点 ID（侧栏选择后写入，见 §3.3）。任何执行机构都能填 |
| `action_direction` | **动作方向（v1.9，v1.13 增加停止）** — 已关联的步骤必填。`same` = 同方向（再次执行），`reverse` = 反方向（复位/返回），`stop` = 停止（只给伺服、电动推杆）。气缸、阀没有 `stop`。没关联或还没选 = `null` |
| `same_position` | **是否同一位置（v1.9）** — 只问伺服 / 电动推杆，且方向是 `same`。`true` 沿用对方检测；`false` 自己填。方向是 `stop` 时不问；已经写下的 true/false 留着，不要改 |
| `max_retry_count` | **重试计数上限** — 仅 decision 类型使用；Agent 读到此值 >0 时生成计数器逻辑 + 超阈值报警跳转 |
| `alarm_tag` | **报警内容（v1.5 引入 / v1.6 语义扩展）** — 内容相同的多个节点 = 同一条报警，Agent 按值合并（见下方 §3.5）。`""` = 未指定；中英文均可（只做精确字符串比较）。⚠️ 只是**参考信息**，**不是 IO 依据**；要占输出点靠信号角色 `alarm_output` |
| `join_mode` | **汇合方式（v1.10）** — 只有汇合块是 `"and"`：全部入线都完成，才走 `on_success_next_step`。其它类型是 `null` |

**前置条件推导（重要）**：

v1.2 起，不再使用 `entry_condition` 或 `entry_devices[]`。前置条件从**图拓扑**推导：

1. 遍历所有节点
2. 对每个节点 N，找到所有 `on_success_next_step == N.node_id` 的上游节点 U
3. 上游节点 U 的 `detections[].signal_alias` 就是触发 N 的条件信号

Agent 需要用此方法构建完整的依赖关系图。

**同时开始和依次往下走（v1.10，写 PLC 必读）**：

| 节点 | 怎么读下一步 |
|------|----------------|
| 普通步骤、结束 | 只有一条成功去向：`flow.on_success_next_step` |
| 判断 | 成功走 `on_success_next_step`，失败走 `on_fail_next_step`。含义与 v1.4 相同 |
| **分支 `type=branch`** | **同时开始**。目标全部在 `outcomes[]`，每条 `action_type` 为 `parallel`，`target_node` 就是要一起启动的那一步。`on_success_next_step` 是空的，不要只读它 |
| **汇合 `type=merge`** | **全部到齐再继续**。`flow.join_mode` 为 `"and"`。等每一条入线都完成，再走 `on_success_next_step` |

例子：步骤「延时0.5s」的 `on_success_next_step` 指向一个分支；该分支的 `outcomes` 里有「伺服输送送袋子」和「取袋气缸上升到位」。延时结束后这两步一起开始，不是先做完一个再做下一个。

旧文件里的分支如果只写了 `on_success_next_step`、没有 `parallel` 出线，读入时那个目标会收进 `outcomes[]`，单一下一步清空。已有的动作方向、检测、备注都保留。

**本步时长和超时（v1.11，写 PLC 必读）**：

| | 本步时长 `duration_ms` | 超时 `timeout_ms` |
|---|---|---|
| 人话 | 要做多久 | 最多等多久 |
| 成功 | 时间到了才算这一步成功，然后才走下一步 | 不管它。它只负责「太久了就报警」 |
| 没填 | `null`：和以前一样，检测或条件满足就算成功 | 默认 5000 毫秒 |

两个都填了：先保持本步时长。时长应当小于或等于超时。这一步还有检测时，时长走完并且检测也满足才成功；检测提前到了也要等时长走完。没有检测时，时长走完就成功（「延时0.5s」人填了 0.5，文件里是 `500`）。本步时长比超时还长时，到了超时先报警，这一步不能算成功。

例子：步骤名叫「取袋吸盘动作2S」，人在面板填了 2 秒 → `duration_ms` 是 `2000`，`timeout_ms` 仍可能是 `5000`。吸盘保持 2 秒后这一步成功。5 秒还没成功才报警。只改了名字、没填本步时长 → `duration_ms` 是 `null`，不要写成 2000。

### 2.6 devices[] — 器件库

**数量口径（BOM 必读）**：

**`quantity` 是物理件数，不是被引用的次数。**

- 「取袋气缸」被下降/上升两步引用 → BOM 里算 **1 件**
- 确实装了 2 个同型同用途气缸 → BOM 里算 **2 件**
- 统计时直接用 `devices[].quantity` 求和，**不按引用次数放大**

**隐藏配套件不在 devices[] 里**，由 Agent 按训练数据自动补。

---

## 三、IO 推导指南

### 3.0 v1.1 → v1.4 改动速查

| # | v1.1 写法 | v1.4 应该怎么写 |
|---|-----------|-----------------|
| 1 | 从 `flow.entry_devices[]` 额外计 DI | **删除**——前置条件从图拓扑推导，不再单独统计 entry_devices |
| 2 | 读 `outcomes[]` 数组仅用于画布渲染 | **普通步骤**仍以 `flow.on_success_next_step` 为唯一下一步。**分支（v1.10）例外**：同时开始的目标以 `outcomes[]`（`action_type=parallel`）为准，`on_success_next_step` 为空 |
| 3 | 函数 option 含 `operator_action` | **恢复**。语义为"HMI软触发 · 不占物理IO"，Agent 跳过此类节点 IO 计数 |
| 4 | `actuator_output` 的 detection section 隐藏 | **注意**——actuator_output 现允许配 detection（配套反馈） |
| 5 | 其余同 v1.1：executors[]/detections[] 按元素计数 | ✅ 不变 |
| — | — | **新增** `flow.related_action_id`——双向执行机构共用 DO 推断（见 §3.3） |
| — | — | **新增** `node.canvas`——⛔ 编辑器画布坐标，**Agent 一律忽略**（见 §2.1） |
| — | — | **新增** `type: decision`——菱形判断框，`detections[]` 为判断依据信号 |
| — | — | **新增** `flow.max_retry_count`——decision 重试上限，>0 时生成计数器逻辑（见 §3.4） |
| — | — | **新增** `flow.alarm_tag`——报警内容，值相同的多个节点合并为一条报警；**不要求配 DO 输出点**（见 §3.5） |
| — | — | **新增** 信号角色 `alarm_notice`（报警提示）——报警但**不占物理输出点**，Agent 跳过 IO 计数（见 §2.4） |
| — | — | **放宽** `flow.related_action_id` 适用范围 cylinder → **cylinder + valve**（见 §3.3） |
| — | — | **v1.7** 伺服 / 电动推杆按 `io_config` 勾选加总，高速点单独标记（见 §3.6）。没写 `io_config` 的旧伺服仍按 v1.6 |
| — | — | **v1.8** `related_action_id` 不再限气缸 / 阀。连通的节点是同一台，勾选点取并集（见 §3.3） |
| — | — | **v1.9** 已关联步骤用 `action_direction` 区分同方向 / 反方向。同方向沿用检测时 DI 不重复计（见 §3.3） |
| — | — | **v1.10** 分支的 `outcomes[]` 是同时开始的全部目标。汇合的 `join_mode` 为 `and`。版本号以保存时的当前值为准（见 §2.5 末） |
| — | — | **v1.11** 新增 `flow.duration_ms`（要做多久）。`timeout_ms` 仍是报警上限。没填时长不要从步骤名字里猜。两个都填时先保持时长，时长大于超时则到超时先报警（见 §2.5） |
| — | — | **v1.12** 伺服 `executors[].motion`：走位置或走速度。当时的确认开关 / 停止信号指向本步已有检测，不另加 DI（见 §3.7） |
| — | — | **v1.13** 走速度只留速度，转起来就成功，一直转到后面的 `stop`。走位置靠伺服到位；双重确认用汇合。伺服 / 电动推杆可填 `action_direction=stop`，这一步不另占点。旧的确认开关、停止信号留着但不要用（见 §3.7） |
| — | — | **v1.18** 卡片显示 `#node_id`。伺服 `has_brake` 不加 PLC 点。温度检测按 1 个温度到达 DI，不按加热套数加。吸盘自带破真空 2 DO；`break_only` 的通大气阀 1 DO。要料见 §4.4 |

### 3.1 IO 推导规则

**Step 1 — 先认台，再数点**（v1.8 认台，v1.9 收紧检测 DI）：
- 用 `flow.related_action_id` 做连通分量（§3.3）。连在一起的节点 = **一台设备**，不要按节点数加台数
- 一台伺服 / 电动推杆：组内勾选取并集，再按 §3.6 加总（`count_executor_io`）。**不要**再套「每个动作 1 个 DO」
- 一台气缸 / 阀：1 个 DO。没关联的，每个动作各算一台
- 对每个 `detections[]` 元素 → 算 1 个 DI（或 AI，根据 signal_type）。这和执行器勾选是另外一笔，伺服原点/极限勾在 `io_config` 里，不要和检测元件重复加
- **检测不重复计**：本步已关联，并且（1）`action_direction` 是 `same` 且确实在沿用对方的检测，或（2）`action_direction` 是 `stop`。气缸 / 阀等同方向就算沿用。伺服 / 电动推杆同方向还要 `same_position` 为 `true`。`stop` 不问位置，本步检测直接不另计。反方向、换了位置、或者还没填方向 → 本步检测照计。沿用时不要把本步 `detections[]` 删掉，只是不加这一笔 DI
- 对 `actuator_output` 的节点，**额外检查** detections[] 是否有配套反馈

直接调 `count_linked_executor_io(nodes)` 就是上面这套。浏览器里单台预览用 `static/js/executor-io.js` 的 `countExecutorIo`，和 `count_executor_io` 同一套。

**v1.18 不要加错的三笔：**
- 伺服 `spec.has_brake`：抱闸由驱动器输出控制，**不加** DI/DO。关联的同台伺服取或，仍然不加。
- 温度检测：`heater_unit_count` 没写按 1，`unit_power_w` 没写按 600。不管套数是几，温度到达信号只算 **1 个 DI**。
- 真空：没有 `break_only` 时，吸合 1 DO，`vacuum_break` 再 +1（自带破真空 = **2 DO**）。`break_only` 的单独破真空/通大气阀只算 **1 DO**。同一台里每一步都是 `break_only` 才按 1；有一步是吸盘就并成 2。旧文件不要凭步骤名改成 `break_only`。

**Step 2 — 按 function 分类**：
- DO：function = `actuator_output` 或 `alarm_output`
- DI：function = `status_feedback` 或 `safety_input`
- AI：signal_type 包含"模拟量"
- Pulse：`control_mode` 含"脉冲"，**或** `io_config.do_pulse === true`（高速脉冲 DO），**或** 旧伺服没写 `io_config` 但 `control_mode` 含「脉冲」（算 1 个高速 DO）

**Step 3 — 特殊器件推断**：
- `servo` → 见 §3.6。总线不占脉冲口；脉冲只算勾上的点
- `electric_actuator` → 见 §3.6。霍尔是高速 DI，伸出/缩回是普通 DO
- `温控表` → 加热控制（DO）+ 温度采集（AI 或 DI）
- `气压表` → 气压采集（DI 或 AI）

**Step 4 — 汇总**：DI 总量、DO 总量、AI 通道数、脉冲点数、轴数 → PLC 选型

### 3.2 典型器件 → IO 映射

| 器件 type | function | 消耗 IO | 说明 |
|-----------|----------|---------|------|
| cylinder | actuator_output | 1 DO | 电磁阀驱动 |
| cylinder | status_feedback | 1 DI | 磁性开关到位检测 |
| servo | actuator_output | 按 §3.6 勾选 | 总线：只加勾上的原点/极限 DI，DO=0。脉冲：勾上的 DI/DO；发脉冲记高速 DO。没写 io_config 且控制模式含「脉冲」→ 1 个高速 DO |
| electric_actuator | actuator_output | 按 §3.6 勾选 | 1～2 个高速 DI（霍尔）+ 伸出 DO + 缩回 DO。没勾 = 0 |
| valve | actuator_output | 1 DO | 同一台多步只算一次（§3.3）。取袋机吸盘吸住/松开就是 1 个 DO |
| photoelectric | status_feedback | 1 DI | 光电传感器 |
| 温控表 | - | 1 DO(加热)+ 1 AI/DO(温度反馈) | 需根据功能拆分 |
| 气压表 | status_feedback | 1 DI 或 1 AI | 取决于类型 |
| indicator | alarm_output | 1 DO | 指示灯 |
| emergency_stop | safety_input | 1 DI | 急停按钮 |

### 3.3 同一台设备只算一次（v1.8 认台，v1.9 加上动作方向）

同一台执行机构会分几步录入：气缸下降/上升、阀吸住/松开、伺服送袋/回接袋位、电动推杆推出/收回。侧栏「关联到之前的动作」写入 `flow.related_action_id`。

**不要再按类型开白名单。** 以后新加的普通执行机构（一台一个输出）走同一套合并，不用改这里。

**判定优先级：**

| 优先级 | 信号 | 说明 |
|--------|------|------|
| **P1 主信号** | `related_action_id` | 侧栏写入，强关联。不限 `cylinder` / `valve` |
| **P2 辅助推断** | 名称方向词 | 仅当没有 `related_action_id`（旧数据）时备用 |

**判定规则 —— 连通分量（⚠️ 不是两两配对）：**

```
Step 1: related_action_id 指向另一个节点 → 这两步连一条边（无向）
        不看执行机构类型
Step 2: 找出所有连通分量
Step 3: 一个分量 = 一台物理设备
        · 伺服 / 电动推杆：各步勾选取并集，再按 §3.6 计一次
        · 气缸 / 阀，以及其它「一台一个输出」的类型：1 个 DO
        · 分量里同一种类型并成一台。一个节点上有两个执行机构、又没和别人关联 → 仍算两台
Step 4: 检测 DI
        · 没填 action_direction，或 reverse：本步 detections[] 每条各计 1 个 DI
        · same，且执行机构不是伺服/电动推杆：本步检测不另计（沿用被关联的那一步）
        · same，且是伺服/电动推杆：same_position 为 true 才不另计；false 或还没答 → 本步检测照计
        · stop（仅伺服/电动推杆）：本步检测不另计，勾选也不要因为多了这一步再加一套。same_position 有值也忽略
        · 勾选点不进检测这笔账，仍按 Step 3 的并集

示例 1：N5(下降)→related=null，N10(上升)→related=5，N18(再次下降)→related=5
        三者一台 → DO=1（两两配对会把 N18 再算 1 次，变成 2）
        N6 / N22 另一台阀 → 再 1 个 DO
示例 2：伺服「送袋」勾了 2 极限 + 报警 DI，以及脉冲 / 方向 / 清报警 DO；
        「回接袋位」关联到送袋，报警没勾
        → 仍是 1 台、3 DI、3 DO（含 1 个高速脉冲 DO），不是 6/6
        电动推杆两步关联同理：2 高速 DI + 2 DO 只算一次
示例 3：两个伺服都没填 related_action_id → 两台
示例 4：「伺服输送送袋子」勾满脉冲那一套；「伺服送袋停止」关联到它，方向是 stop
        → 仍是 1 台，点数与只有送袋那一步时相同。停止步自己的检测不加 DI
```

程序以 `count_linked_executor_io(nodes)` 为准。返回 `devices`（台数）、`di`、`do`、`hs_di`、`hs_do`，以及 `cylinder_valve_do`（气缸和阀一共几个输出，已经按关联合并）。

**没有 related_action_id 时的推断：**
- 同名称 + 同方向词（伸出/缩回、下降/上升、送袋/回位）+ 同型号 → 很可能是一台
- 仍建议用 `related_action_id` 写明。名称推断只是旧数据的备用

### 3.4 decision 节点重试计数（v1.4 新增）

decision 类型节点带有**条件判断 + 重试计数器**。Agent 需要正确处理以下逻辑：

```
IF Node.type == 'decision' AND Node.flow.max_retry_count > 0 AND Node.flow.on_fail_action == 'retry'
THEN → 生成 PLC 计数器指令：
     - CTR_计数器 preset = Node.flow.max_retry_count
     - LD 失败信号 → CNT CTR_计数器
     - LDI CTR_计数器.CT → SET ALARM_STOP（超限报警）
     - CNT CTR_计数器.DN → ON_SUCCESS跳转（成功继续）
```

- `on_success_next_step`：重试未超时，走下一步
- `on_fail_next_step`：可以指向编号更小的节点（循环），与 max_retry_count 配合实现"最多重试 N 次"
- Agent 必须检查 `max_retry_count`，不可无限重试

### 3.5 报警合并 — `flow.alarm_tag`（v1.5 引入 / v1.6 语义扩展）

**问题**：同一条报警常由多个节点触发（取袋失败、放袋失败都归同一条）。
只按节点数统计的话，会各做一套报警处理 —— 而它们其实是同一回事。

**判定规则**：

```
IF 多个节点 n1, n2, … 满足 n.flow.alarm_tag 非空 且 值完全相同
THEN → 视为【同一条报警】：
     - 合并统计（不再按节点数各算一份）
     - 报警文字：合成 1 条
     - 触发条件：各节点的失败条件用 OR 合并（任一触发即报警）
```

| 情形 | Agent 行为 |
|------|-----------|
| `alarm_tag` 非空且相同 | **合并**为同一条报警（OR 触发） |
| `alarm_tag` 为空 `""` | 未指定 → 各节点按独立报警处理（与 v1.4 相同） |
| 值仅"看起来像"（如名字相似） | **不合并** —— 只做精确字符串比较，大小写敏感，不做模糊匹配 |

> ⚠️ **别把它当 IO 依据。**
> `alarm_tag` 只是「这几处是同一条报警」的**参考信息**，**不代表该节点一定要配 DO 输出点**。
> 报警有时只是给后期写程序用的参考信息，未必对应一个物理输出。**要不要占点，看信号角色**：
> - `alarm_output`（报警指示 DO）→ **占 1 个 DO**（接指示灯 / 蜂鸣器）
> - `alarm_notice`（报警提示，v1.6 新增）→ **不占任何点**
>
> 要不要分配报警位、要不要占 DO/DI，一律看该节点的**信号角色（`function`）+ `executors[]` / `detections[]`**，
> 以及器件库里有没有对应器件 —— **`alarm_tag` 不参与 IO 推导**（§3.1 的口径不变）。

**编辑器侧（v1.6）**：所有非结构节点（step / decision）常驻一行「报警内容（可选）」。
候选下拉「已用过的 ▾」的货源 = ① 所有**填过内容**的节点；② 所有**信号角色 = `alarm_notice`** 的节点
（未填内容时取**节点名**兜底）→ 「标上角色」这一步就**等于把这条报警登记进候选池**，
后一个同报警的块打开下拉就有东西可选（v1.5 只有第 ① 类，首个报警块不填时后面就永远选不到）。
把角色切成 `alarm_notice` 且内容为空时，编辑器会用**节点名自动预填**（可改），
所以由同一块复制出的副本天然同名、**自动就是同一条报警**。填完后按内容提示还有哪些节点是同一条。

**注意与器件去重的区别**（两条路互不替代）：

| 要表达什么 | 用什么 | 例 |
|-----------|--------|-----|
| 同一个**物理器件** | `device_id` 引用器件库同一条记录 | 两个节点都引用 `DV-3`「三色灯·红」 |
| 同一条**报警事件** | `flow.alarm_tag` 填同一个值 | 两个节点都填 `"ALM_BAG_PICK"` |

报警文字这类**逻辑**信息 `device_id` 表达不了；反过来 `alarm_tag` 也不描述数量、更不描述 IO。
两者都要时**同时填**即可。

---

### 3.6 伺服 / 电动推杆：按勾选加总（v1.7）

统计函数：`core/schema.py` 的 `count_executor_io(executor)`。返回 `di`、`do`、`hs_di`、`hs_do`。`hs_di` / `hs_do` 已经包含在 `di` / `do` 里，用来标高速点（PLC 高速计数输入、高速脉冲输出）。

勾选写在 **流程节点的 executor** 上，不写器件库。器件库空着也能记这些点。本版不做选型。

**伺服要先选控制方式，再勾点。**

| control_bus | 能勾的点 | 怎么加 |
|-------------|----------|--------|
| `bus` 总线 | 原点信号、正向到头、反向到头 | 勾几个算几个 DI。DO = 0。发脉冲 / 方向 / 报警 / 清报警即使 JSON 里为 true 也不算 |
| `pulse` 脉冲 | 上面三个输入，再加上发脉冲（高速输出）、方向、伺服报警、清报警 | 勾上的 DI、DO 相加。只有「发脉冲」算高速 DO |

例子（验收口径）：

1. 总线，原点 + 正向到头 + 反向到头都勾 → **3 DI、0 DO**。
2. 脉冲，正向到头 + 反向到头 + 伺服报警，再加上发脉冲 + 方向 + 清报警 → **3 DI、3 DO**，其中 **1 个是高速脉冲 DO**。
3. 电动推杆，两路霍尔 + 伸出 + 缩回 → **2 DI、2 DO**，其中 **2 个是高速 DI**。

**同一台设备的第二步不要再加一遍。** 先按 §3.3 并成一台，勾选取并集，再把合并后的执行器交给 `count_executor_io` **一次**。送袋和回接袋位都是例子 2 → 仍是 3 DI、3 DO，不是 6/6。推杆两步都是例子 3 → 仍是 2 DI、2 DO。

**旧数据（没有 `io_config.control_bus`）：**

| 看到什么 | 点数 |
|----------|------|
| `type=servo` 且 `control_mode` 含「脉冲」，一个点都没勾 | 0 DI、1 DO，这 1 个是高速 DO。取袋机「伺服输送送袋子」就是这种，不要改文件 |
| `type=servo`，没写控制方式，也没勾 | 0 DI、1 个普通 DO（v1.6「每个动作 1 DO」） |
| 已经写成 `control_bus=pulse` 但一个点都没勾 | 0 DI、0 DO。用户选过脉冲、明确不要这些点，不再套旧的 1 个高速 DO |
| `type=electric_actuator` 没勾 | 0。不要另加 1 DO |

气缸、阀、检测元件 **不要** 走这个函数的结果去替换原来的 1 DO / 1 DI。这个函数对它们返回全 0。

`motion`（运行方式，§3.7）**不参加**上面的加减。旧文件里若还写着确认开关或停止信号，也不要给伺服多加一个 DI 或 DO，也不要拿它们判断成功。

---

### 3.7 伺服运行方式与停止（v1.13，写 PLC 必读）

数据在 **`executors[].motion`**。只读 `type=servo` 的执行器来决定走位置还是走速度。没有这个键 = 这一步还没选怎么走，按 v1.11 原来的检测或本步时长完成，**不要编一个位置或速度**。

| 字段 | 含义 |
|------|------|
| `mode` | `position` 走位置；`velocity` 走速度；空或没有键 = 还没选 |
| `target` | 目标位置，数字。可以是 0 或负数。没填是 `null` |
| `unit` | 位置的单位，人写的原文。没写按 `mm`。不要把 `mm` 自行换算成脉冲 |
| `position_ref` | `absolute` 绝对位置；`relative` 相对当前位置。没选是 `null` |
| `speed` | 走速度时的速度，只是一个数字。**不要当成 mm/s 去换算**，单位以后再定 |
| `confirm_detection` | **旧字段，留着但不要用。** v1.12 曾是走位置的到位确认开关。v1.13 起成功不看它 |
| `stop_detection` | **旧字段，留着但不要用。** v1.12 曾是走速度的停止信号。v1.13 起不停在这一步，也不要等它 |

**走位置**

- 伺服报到位（in-position）就成功。一直不到位，用本步 `flow.timeout_ms`，到点走 `on_fail_action`。
- 还要一个检测开关一起确认：不要读 `confirm_detection`。图上会有一条伺服的路、一条检测的路，汇合（`join_mode=and`）等两边都到。只到一边就继续等。超时还没齐 → 失败（报警）。用来抓住丢步、碰撞。
- 文件里若还有 `confirm_detection`：不要等这个开关，不要因为它对不上就判失败，也不要为它新建检测。

**走速度**

- 伺服已经按 `speed` 转起来，这一步就成功，然后走下一步。不要求伺服报到位，也不要等任何停止信号。
- 伺服继续转。哪一步让它停：后面有一步 `related_action_id` 指到这台，且 `action_direction` 为 `stop`。
- 没填 `speed`：不要猜一个速度。不要因为没有 `stop_detection` 就判失败。
- 文件里若还有 `stop_detection`：不要等它，不要把它当成这一步的完成条件。

超时就是这一步原来的 `timeout_ms` / `on_fail_action`。不要再做一个「运行超时」。走速度在转起来之后这一步已经成功，超时不再拿来等停止信号。

**停止（`action_direction=stop`）**

- 只给伺服、电动推杆。气缸、阀没有这个方向。
- 例子：节点名「伺服送袋停止」，`related_action_id` 指向「伺服输送送袋子」，`action_direction` 是 `stop`。
- 同一台设备。发停止命令。不要按这一步上留下来的 `motion` 再走一个位置或速度。
- 不另加 DI/DO。这一步的 `detections[]` 不计。`same_position` 不用看。
- 电动推杆：停这台，用已经计过的伸出/缩回输出，不要新加一个停止点。

**点数**

运行方式不改伺服勾选（原点、极限、脉冲、方向等）。关联在一起的步骤仍按 §3.3 并成一台。同方向是否沿用检测仍看 `action_direction` / `same_position`。`stop` 这一步的检测不加。每一步的 `motion` 不要合并（去的位置和回来的位置不是同一个数）；`stop` 那一步的 `motion` 不要执行。

**信号角色**

不是「执行动作」（`function` 不是 `actuator_output`）时，人在编辑器里会看到一句建议，程序不会替他改角色，也不会清掉 `motion`。写 PLC 时照样读 `motion`。角色要不要改，留给审核，不要自己改 `function`。

界面没显示这一栏时（汇合，或方向选了停止），已经写下的 `motion` 和旧开关还在，不要删。

---

## 四、完整 BOM 生成（含隐藏元件）

### 4.1 可见元件来源

| 来源 | 取什么 | 件数怎么算 |
|------|--------|-----------|
| `devices[]` | `category=field` 的器件 | **`quantity` 直接求和** |
| `nodes[].executors[]` / `detections[]` | `device_id` 为空但字段有内容的条目 | 每个元素算 **1 件** |

### 4.2 隐藏配套件（训练数据）

```json
{
  "hidden_components": [
    { "name": "主电路空气开关", "type": "空开", "sizing_basis": "sum_of_power", "notes": "总功率 * 1.2 裕量" },
    { "name": "控制回路交流接触器", "type": "接触器", "notes": "PLC供电 + 所有线圈负载" },
    { "name": "控制电源变压器", "type": "变压器", "spec": "AC380V→DC24V" },
    { "name": "转换开关", "type": "转换开关", "notes": "手动/自动模式切换" },
    { "name": "保险丝/熔断器", "type": "fuse", "notes": "只在 220V 控制电路引出加 1 组，见 §4.4。加热棒回路不加" },
    { "name": "继电器KA", "type": "relay", "count_estimation": "基于信号隔离需求" },
    { "name": "接线端子", "type": "terminal_block", "quantity_note": "按外部 IO 与电源线粗估，标注初估·待画图反推；精确片数由画图 Agent 回写" }
  ]
}
```

### 4.3 知识增长机制

遇到新型号/新元件：向用户询问作用→写入 `cache.db::knowledge_cache`→下次自动使用。

物料编码不写进脚本。用到时从外部常用库字典读取。流程图画得不标准、信息不全，或同一位置有多个候选时，按 §4.5 标成「待判断项」，流程继续往下走。

### 4.4 选型与要料（v1.18）

请购打底由 `core/parts_draft.py` 按 `core/parts_rules.default.json` 和外部器件库生成，接口见 `docs/PHASE4_IO_BOM_SPEC.md`。写清单时用下面这些，**不要因此改 §3 的点数**。没在这里写明型号的，只查企业档案，不要编造。物料编码从外部常用库字典读取，不写进脚本（§4.5）。气缸磁性开关以企业「气缸型号 ↔ 磁性开关与安装码对照表」为准；公司现有全部是两线，选型与要料默认只选两线。设备默认必配触摸屏。要料清单里有继电器模组或 IO 模组时，同时列出对应模组线。2026-12-18 拍板的五条默认件：滤波器优先端子台型、柜内插座默认 3 孔、K 型热电偶默认 0.5m、熔断器只在 220V 控制引出加 1 组、端子排先粗估再由画图反推。

| 条件 | 要料 |
|------|------|
| 伺服勾了带刹车（`spec.has_brake`） | 不另占 PLC 输出。配西门子 2CO 中间继电器（带底座）。抱闸仍由驱动器输出控制 |
| 流程图里有伺服 | 必选伺服变压器 |
| 温度检测 | 温控表、固态继电器、K 型热电偶、加热棒的数量都等于 `heater_unit_count`（没写 = 1）。加热棒默认 `unit_power_w`（没写 = 600W/根），由温控表控制。总功率 = 数量 × 单根功率。温度到达仍是 1 个 DI。另配西门子 1CO 过温保护继电器（带底座）。加热防干烧由这只继电器的触点物理断开加热棒电路 |
| 气压检测 | 一般由机械清单提供，不进电气要料清单。画在流程里的压力检测，DI 照旧计。吸盘负压检测同样默认由机械供、不进电气要料清单；流程图里画出来的，DI 照算 |
| 转换开关 SA | 默认天得电门开关，按总电流选 16A 或 25A |
| 单相滤波器 | 固定上恒 SH420-16，用于 220V 开关电源与控制回路滤波。默认优先选端子台型 `2YQ00900600043`（`SH420-16-TB`） |
| 柜内插座 | 默认 3 孔 `2DQ00800100054`（`EA9XN310`） |
| K 型热电偶 | 默认常用 0.5m `2DQ01200400005`（`AT13B-0.5M-K`）。数量仍等于加热单元数量 |
| 熔断器 | 只在 220V 控制电路引出位置加 1 组：1 座 `2DQ01200900002`（`KF-32K`）+ 1 芯 `2DQ01200900004`（`KFS-B04`）。加热棒回路不单独加熔断器 |
| 端子排 | 跨 Agent。选型/要料只按外部 IO 与电源线粗估片数，标注「初估·待画图反推」。最终精确片数由画图 Agent 按实际外接线数量反推，回写要料清单 |
| 西门子中间继电器 | 过温保护及普通单触点用 1CO；伺服刹车用 2CO。都带底座 |
| 光电 | 按量程最大选（`detect_distance`） |
| 加料 / 振动控制器 | 不再默认追问。只有流程图明确画了加料流程时，才按该步所注方式触发 |
| 气缸 | 选型时用对照表自动匹配磁性开关和安装码。表里没有的不要补一个看起来像的型号。磁性开关公司全部用两线、默认只选两线（如 G 槽 `2DQ00200200005` `CMSG-020`）。编码名称里「Q8已发更改单取消」等历史备注忽略，仍用两线，不选三线 NPN `DMSG-020` |
| 触摸屏 | 设备默认必配。品牌与 PLC 一致。欧姆龙 10 寸固定 `2YQ00100200013`（`NB10W-TW01B-V1`）。原名里「库存 9 台待用于 Q30」是历史备注，忽略 |
| 继电器模组 / IO 模组 | 有模组必配对应模组线。要料清单里选了继电器模组或 IO 模组，就必须同时列出对应的模组线。乾德 R16T 模组配 `3DL00100100157` `K20NZ-020M-R16T`；R32C 模组配 `3DL00100100156` `K40NZ-020M-301` |

### 4.5 脚本 + Agent 五步闭环与系统自检

流程图没法保证每次都画得完全标准，常用元器件清单也会随时间更新。选型与下游因此遵守两条：

- 物料编码不写进脚本，用到时从外部常用库字典读取。
- 遇到画得不标准的流程，标出「待判断项」继续做，不把整条流水停死。

整套电气多 Agent 的选型与下游按五步闭环：

1. **Agent 初看流程图。** 抓明显画岔、漏勾。例如步骤名叫「通大气阀」，却漏勾单独破真空。
2. **脚本按最新字典打底。** `core/parts_draft.py` 算点、套固定件、跑必配联动、查真实编码。信息不全、不标准，或一个位置有多个候选时，标出「待判断项」，不把流程停死。
3. **Agent 补齐判断。** 结合《选型手册》和样本消化待判断项。尽量少打扰人。实在拿不准的，集中问工程师。
4. **脚本硬校验 + 导出。** `core/parts_check.py` 核对每条编码都在真源库里，配套件没有漏（底座、模组线、伺服变压器等），再由 `tools/parts_list.py export` 或 `/api/parts/export` 导出 UTF-8 BOM 表格。细则见 `docs/PHASE4_IO_BOM_SPEC.md`。
5. **Agent 终审 + 系统自检。** 用工程常识复核整机结果，并检查系统本身：流程图少字段、脚本规则有漏洞、常用库或手册互相矛盾或已经过时。主动写出「系统优化建议」。工程师点头后，再改系统和规则。

### 4.6 Agent 接入

工程师在软件顶栏点 **开始要料** 即可启动，不必另写提示词，也不必手敲打底命令。接入细则见 `docs/AGENT_ACCESS.md`。

- 系统窗口 / API：Agent 调 `/api/agent/*`。窗口显示当前环节任务、它读了什么、输出、提问，并允许工程师回复。判断环节由接入的 Agent 完成。
- 本机 Agent：选 Codex、WorkBuddy 或豆包工作后点启动，系统把当前环节任务交给能接收任务的 Agent。只打开软件不算完成。交不出去时窗口写明还差哪一步。若该软件里能看到上下文就在那里交互；看不到则仍在本系统窗口显示。
- Agent 主动接入：调用 `attach` 或 `POST /api/agent/attach`。接入后立刻拿到当前环节、规则、流程图、器件库位置和上一环节交接，并从该环节继续。
- 每个环节有自己的规则。进入下一环节开新对话，只交接已确认决定、清单摘要、IO、结果位置和未解决问题。
- 工具接入层是本机 HTTP 与 MCP。程序侧继续做打底和硬校验。不改 Schema 版本，不改 `data/nodes.json`。

---

## 五、executors[].parameters 参考字段

`parameters` 是**开放扩展容器**，只放电气侧需要的信息。**机械尺寸一律不记**：
气缸只填 `model` + `control_mode`，缸径 / 行程等由 Agent 按型号自行推断。

| type | 常用参数 |
|------|---------|
| `servo` | `distance_mm`, `speed_mms`, `encoder_ppr` |
| `conveyor` | `speed_mms`, `width_mm` |
| `valve` | `port_count`, `voltage` |
| `indicator` | `color`, `voltage` |
| `emergency_stop` | `contacts`, `wiring` |

---

## 六、手动补充元件

```json
"manual_additions": [
  { "name": "运行指示灯", "type": "indicator", "wiring": "DO", "notes": "" }
]
```

独立于 nodes，无 function 和 flow 字段。Agent 同样将其视为独立元件进行 IO 统计。

---

## 七、快速查询

| 你要做的事 | 看这些数据 |
|-----------|-----------|
| 统计 DI 总数 | 每个要计的 `detections[]` 元素 1 个 DI，再加上同一台伺服 / 电动推杆勾选的并集（§3.3 + §3.6）。同方向且沿用检测的那一步，检测不加第二遍。温度检测不按 `heater_unit_count` 加。伺服 `has_brake` 不加。两笔不要重复加同一点 |
| 统计 DO 总数 | 先按 §3.3 把 `related_action_id` 连在一起的节点并成一台。气缸 / 阀每台 1 DO。伺服 / 电动推杆用 §3.6，不要再加 1。`has_brake` 不加。吸盘自带破真空 2 DO，`break_only` 1 DO |
| 卡片上的步骤号 | `#` 加 `node_id`。属性标题同一号。不是字段 |
| 写请购清单 | 先看 `docs/PHASE4_IO_BOM_SPEC.md`，口径仍是 §4.4。气压检测和吸盘负压检测都不进电气清单，画出来的 DI 照算。气缸磁性开关默认只选两线。设备默认必配触摸屏，品牌跟 PLC。有继电器/IO 模组必配对应模组线。有伺服必配伺服变压器。刹车用西门子 2CO，过温用 1CO。单相滤波器优先端子台型 `2YQ00900600043`（`SH420-16-TB`）。柜内插座默认 3 孔 `2DQ00800100054`（`EA9XN310`）。K 型热电偶默认 0.5m `2DQ01200400005`（`AT13B-0.5M-K`）。熔断器只在 220V 控制引出加 1 座 `2DQ01200900002`（`KF-32K`）+ 1 芯 `2DQ01200900004`（`KFS-B04`），加热棒回路不加。端子排按外部 IO 与电源线标「初估·待画图反推」，精确片数由画图 Agent 回写 |
| 选型与下游怎么跑 | §4.5。Agent 初看流程图 → 脚本按最新字典打底并标待判断项 → Agent 补判断 → 脚本硬校验后导出 → Agent 终审并自检系统。编码从外部常用库字典读，不写进脚本 |
| 怎么启动要料并接入 Agent | §4.6 和 `docs/AGENT_ACCESS.md`。软件里点「开始要料」，或让 Agent 调 `attach` |
| 找需要脉冲点的轴 | `io_config.do_pulse=true`，或旧伺服没写 `io_config` 且 `control_mode` 含「脉冲」（算 1 个高速 DO） |
| 知道用了几个气缸 | `devices[]`：`category=field & type=cylinder` → `quantity` 求和 |
| 查某颗器件的权威参数 | `devices[]` 按 `device_id` 查 |
| 推断前置条件 | 反向邻接表：谁指向这个节点 |
| 推断需要哪些配套元件 | 参照 training samples 中的 `hidden_components` 模式 |
| 找出同时开始的几步 | `type=branch` 的 `outcomes[]`，每条 `action_type=parallel` |
| 找出要等齐再继续的地方 | `type=merge` 且 `flow.join_mode` 为 `and` |
| 这一步要保持多久 | `flow.duration_ms`（毫秒）。`null` = 没有固定时长。不要读步骤名字 |
| 伺服这一步怎么走完 | `executors[].motion`（§3.7）。`position` 走位置，伺服到位就成功。`velocity` 走速度，转起来就成功，一直转到后面的 `stop`。旧的确认开关、停止信号留着但不要用 |
| 哪一步把伺服或电动推杆停下 | 关联到这台，且 `flow.action_direction` 为 `stop`。不另占点 |

---

## 八、版本管理

- **Schema v1.18**：本文件描述的最终结构。点数以 `count_linked_executor_io` 为准，要料以 §4.4 为准。2026-12-18 补进五条默认选型（端子台型滤波器、3 孔插座、0.5m K 型热电偶、熔断器只加在 220V 控制引出、端子排初估后由画图反推）和 §4.5 五步闭环。仍是 v1.18，不改点数、不改字段
- Schema 变更需同时更新本文件与 `docs/SCHEMA.md`
- v1.18 相对 v1.17：卡片和属性标题显示 `#node_id`。伺服 `has_brake` 不加 PLC 点，要料配西门子 2CO（带底座），有伺服必选伺服变压器。温度检测增加加热单元数量和单根功率，温度到达仍是 1 DI；要料按套数计温控表、固态继电器、K 型热电偶和加热棒，并配西门子 1CO 过温保护继电器。`break_only` 的通大气阀是 1 DO，吸盘自带破真空仍是 2 DO
- v1.13 相对 v1.12：走速度只留速度，转起来就成功，直到关联的 `stop`。走位置靠伺服到位，双重确认用汇合。伺服 / 电动推杆的 `action_direction` 增加 `stop`，这一步不另占点。旧的 `confirm_detection` / `stop_detection` 留着，不要用来判断成功（§3.7）
- v1.12 相对 v1.11：伺服增加 `executors[].motion`（走位置 / 走速度）。当时的确认开关和停止信号指向本步已有检测，不另加 DI，勾选点不变。没填则不要写出这个键。v1.13 起这两个开关不再参与成功判断
- v1.11 相对 v1.10：新增 `flow.duration_ms`（本步要做多久，毫秒；空着就是没有固定时长）。`timeout_ms` 仍是最多等多久就报警。不要从步骤名字里拆时间。保存和导出写当前版本号。打开旧文件只补 `duration_ms: null`，已有内容保留（§2.5）
- v1.10 相对 v1.9：分支表示同时开始（`outcomes[]` / `parallel`）；汇合 `join_mode=and` 表示全部入线完成才继续。保存和导出写当前版本号。打开旧文件只补缺的字段（§2.5）
- v1.9 相对 v1.8：已关联步骤增加 `action_direction` / `same_position`。同方向沿用检测时，本步检测 DI 不重复计；反方向各计（§3.3）
- v1.8 相对 v1.7：`related_action_id` 适用所有执行机构。连通的节点是同一台，勾选点取并集（§3.3）。气缸 / 阀仍是每台 1 个 DO
- v1.7 相对 v1.6：伺服 / 电动推杆的 DI、DO 改按 `executors[].io_config` 勾选加总（§3.6）。旧节点没有该键时，数法与 v1.6 相同
