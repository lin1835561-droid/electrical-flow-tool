# 电气流程工具 — JSON Schema 定义

> 建立于: 2026-09-16
> 版本: **v1.16**（气缸端名称、双电控 2 DO、变频多段速 +2 DO、加热温度到达。保存时写当前版本号，2026-10-14）
> 说明：这是整条工作流的**核心契约**。流程图编辑器输出这个结构，Agent 1-4从这里读取各自需要的字段子集并增强它。

---

## 数据流转规则

| 阶段 | 写入者 | 读者 | 说明 |
|------|--------|------|------|
| `project` | 编辑器(程序) | Agent 1-4 | 项目名称、PLC型号等 |
| `devices` | 编辑器(程序) | Agent 1-4 | 器件库：一个物理器件登记一次，节点用 device_id 引用（v1.1 新增） |
| `nodes` | 编辑器(程序) | Agent 1-4 | SFC节点，拖拽生成 |
| `manual_additions` | 编辑器(程序) | Agent 1-4 | 手动补充的元件 |
| `io_assignments` | **Agent 1** 写入 | Agent 2-4 + 程序 | 选型后填充 |
| `bom_summary` | **Agent 1** 写入 | Agent 2-4 + 程序 | 选型后生成 |
| `drawing_instructions` | **Agent 2** 写入 | 程序(DXF渲染器) | 画图后输出绘图指令 |
| `plc_code_frame` | **Agent 3** 写入 | 程序(代码生成器) | 编程后输出代码结构 |
| `hmi_design` | **Agent 4** 写入 | 程序(HMI导出器) | HMI推理后输出设计描述 |

每个Agent只读写自己负责的字段，其他Agent的字段当输入只读。

---

## 顶层结构

```json
{
  "schema_version": "1.16",          // 版本号（必填）。保存和导出一律写当前版本，不沿用文件里的旧号
  "project": { ... },                // 项目元信息
  "devices": [ ... ],                // 器件库（v1.1 新增）
  "nodes": [ ... ],                  // SFC 节点（拖拽编辑器的产出）
  "manual_additions": [ ... ],       // 手动补充的不在流程中的元件
  "io_assignments": [ ... ],         // Agent 1写入：IO分配表
  "bom_summary": { ... },            // Agent 1写入：BOM汇总
  "drawing_instructions": { ... },   // Agent 2写入：绘图指令
  "plc_code_frame": { ... },         // Agent 3写入：PLC代码框架
  "hmi_design": { ... }              // Agent 4写入：HMI设计
}
```

---

## 1. 项目信息

```json
{
  "schema_version": "1.16",             // 版本号（必填）。保存和导出一律写当前版本，不沿用文件里的旧号
  "project": {
    "name": "string",                   // 项目名称（必填）
    "equipment_name": "string",          // 设备名称（必填）
    "description": "string",             // 设备描述（选填）
    "created_by": "string",             // 创建者姓名（自动记录）
    "created_at": "string",             // ISO8601时间戳
    "plc_model": "string",              // PLC型号（初始为空，Agent1选型后填入）
    "plc_family": "enum[三菱|西门子|欧姆龙|其他]", // PLC品牌系列（Agent1填写）
    "plc_io_reservation_di": "integer",  // PLC DI预留通道数（Agent1填写）
    "plc_io_reservation_do": "integer"   // PLC DO预留通道数（Agent1填写）
  }
}
```

---

## 2. SFC节点（核心数据 — 编辑器产出，Agent消费）

每个 Node 代表设备流程中的一个**物理动作步骤**。节点分两层含义：
- **SFC 结构层**（`type`）：描述这个节点在流程图中的逻辑角色（步/汇合/分支/结束）
- **电气实体层**（`executors[]` + `detections[]`）：描述实际用了什么元器件、它做什么事

> **v1.1 变更**：一个节点可以有**多个并行动作**和**多个反馈回路**，所以 `executors[]` / `detections[]` 是数组。
> 旧的单对象 `executor` / `detection` **保留为兼容镜像**（= 数组首元素），详见 §2.1。

```json
"nodes": [
  {
    "node_id": 1,                       // 序号（从1开始递增，编辑器管理）
    "name": "string",                   // 动作名称（如"取袋气缸下降到位"）
    "type": "enum[step|merge|branch|end|decision]", // SFC节点类型，decision=条件判断+计数器（v1.4新增）

    /* ── 信号角色 ── */
    "function": "enum[actuator_output|status_feedback|safety_input|operator_action|alarm_output|alarm_notice|other]",
    // actuator_output  = 执行动作产生 DO（气缸伸缩、吸盘真空、伺服启动等）
    // status_feedback   = 状态信号提供 DI（到位检测、温度到达、气压到达等）
    // safety_input      = 安全保护输入 DI（门窗检测、急停、过载等）
    // operator_action   = 人工操作，走 HMI 通讯，**不占物理 IO**
    // alarm_output      = 报警指示输出 DO（要接蜂鸣器 / 指示灯 → 占 1 个输出点）
    // alarm_notice      = 报警提示，**不占物理 IO**（v1.6）—— 只是「这里有一条报警」的参考信息
    // other             = 以上都不是，自由文本扩展

    /* ── 执行机构 ── */
    "executors": [
      {
        "device_id": "string",          // 引用 devices[]；为空=内联器件
        "type": "string",               // 开放扩展。下拉见 §2.11。自定义类型写成 custom:<id>
        "model": "string",
        "parameters": {},               // 开放袋。界面按类型藏起来时原样保留，不要因为没显示就清空
        "control_mode": "string",       // 保留。气缸 / 旧阀：单电控 / 双电控。伺服旧数据里常见「脉冲控制」
        "io_config": {                  // v1.7 可选。没配时整键省略，不要写成全 false
          "control_bus": "bus|pulse|\"\"", // 伺服先选这个。电动推杆留空
          "di_home": false,             // 原点，输入
          "di_limit_pos": false,        // 正向到头，输入
          "di_limit_neg": false,        // 反向到头，输入
          "di_alarm": false,            // 伺服报警，输入。只在脉冲时计入
          "do_pulse": false,            // 发脉冲，高速输出。只在脉冲时计入
          "do_direction": false,        // 方向，输出。只在脉冲时计入
          "do_alarm_reset": false,      // 清报警，输出。只在脉冲时计入
          "hs_di_1": false,             // 电动推杆霍尔 1，高速输入
          "hs_di_2": false,             // 电动推杆霍尔 2，高速输入
          "do_extend": false,           // 电动推杆伸出，输出
          "do_retract": false           // 电动推杆缩回，输出
        },
        "motion": {                     // v1.12 可选，v1.13 改了怎么算成功。只给伺服用。没填时整键省略，不要编一个位置或速度
          "mode": "position|velocity|\"\"", // position=走位置，velocity=走速度。空字符串=还没选
          "target": "number|null",      // 目标位置。不限制正负和大小。null=没填
          "unit": "string",             // 位置单位，自由文本。没写时按 mm。人改成别的字就按那个字，不要自行换算
          "position_ref": "absolute|relative|null", // absolute=绝对位置，relative=相对位置
          "speed": "number|null",       // 走速度时的速度。只是一个数，单位以后再定，不要当成 mm/s 去换算
          "confirm_detection": { "index": 0, "signal_alias": "string" }, // 或 null。v1.12 旧字段。v1.13 起不要用它判断成功，读到了留着
          "stop_detection": { "index": 0, "signal_alias": "string" }      // 或 null。v1.12 旧字段。走速度不再靠它停下，读到了留着
        },
        "spec": {                       // v1.15 可选。没填时整键省略。跟当前类型无关的键留着，界面藏起来不删
          "controller_model": "string", // 电动推杆：控制器型号
          "actuator_mode": "comm|pulse|discrete|\"\"", // 通讯 / 脉冲 / 开关量。空 = 旧数据，仍按霍尔 + 伸出/缩回计
          "power": "string",            // 变频、普通电机、加热、振动器。自由文本
          "voltage": "string",          // 加热
          "speed_mode": "multi|analog|comm|\"\"", // 变频：多段速端子 / 模拟量 / 通讯
          "direction_mode": "single|reversible|\"\"", // 普通电机：单向 / 正反转
          "temp_control": "meter|plc|\"\"", // 加热：温控表 / PLC。空 = 按 PLC，1 个 DO。温控表自己投切固态继电器；PLC 占 1 个 DO 去驱动固态继电器
          "end_a_name": "string",       // 气缸 A 端名称。空 = 伸出。不改已有检测别名
          "end_b_name": "string",       // 气缸 B 端名称。空 = 缩回
          "temp_reached": false,        // 加热：温度到达信号。只在为 true 时写出，+1 DI
          "reversible": false,          // 变频正反转。只在为 true 时写出
          "fault_signal": false,        // 变频故障信号
          "thermal_relay": false,       // 普通电机热继电器
          "vacuum_detect": false,       // 吸盘：真空检测
          "vacuum_break": false,        // 吸盘：破真空阀
          "home": false,                // 步进：原点
          "speed_adjust": false,        // 振动器：调速。不另占数字点
          "type_name": "string",        // 自定义类型的显示名（从类型库抄过来，计数不读库文件）
          "custom_di": 0,               // 自定义类型的 DI。没写这个键 = 0
          "custom_do": 1                // 自定义类型的 DO。没写这个键 = 1
        },
        "fields": {}                    // v1.15 可选。自定义类型在这一步填的值，键是类型库字段的 key。空则省略
      }
    ],

    /* ── 检测元件 ── */
    "detections": [
      {
        "device_id": "string",
        "type": "string",               // v1.14：磁性开关 / 光电传感器 / 接近开关 / 压力 / 温度 / 称重 / 料位 / 编码器 / 自定义。空串=没选
        "part_model": "string",
        "signal_alias": "string",
        "signal_type": "string",
        "measured_object": "string",    // 被测物。每种类型都有，可空。如 编织袋 / 大米 / 气缸活塞
        "photo_method": "string",       // 仅光电：对射 / 漫反射 / 反射板 / 背景抑制 / 其他
        "detect_distance": "string",    // 光电、接近开关。自由文本，如 100mm
        "sensor_size": "string",        // 接近开关尺寸，如 M8 / M12 / M18
        "pressure_sign": "string",      // 压力：正压 / 负压
        "pressure_form": "string",      // 压力：开关 / 带显示的表
        "range_text": "string",         // 压力、称重的量程
        "temp_sensor_kind": "string",   // 温度：K / J / PT100 … 
        "sensor_count": "string",       // 称重传感器数量
        "weigh_readout": "string",      // 称重：仪表 / 模块
        "level_method": "string",       // 料位：阻旋 / 电容 / 音叉 / 其他
        "pulses_per_rev": "string",     // 编码器每圈脉冲数
        "cylinder_end": "extend|retract", // v1.15 可选。气缸勾选自动生成的伸出/缩回到位。没有就不要写这个键
        "fields": {},                   // v1.15 可选。自定义检测类型在这一步填的值。空则省略
        "legacy_executor": {}           // 可选。从执行器迁过来、检测字段放不下的残留。没有就不要写这个键
      }
    ],

    /* ── 兼容镜像（deprecated，v2.0 移除）── */
    "executor":  { /* = executors[0] */ },
    "detection": { /* = detections[0] */ },

    /* ── 流程衔接 ── 成功/失败分支逻辑 ── */
    "flow": {
      "on_success_next_step": "number|null",  // 成功→下一步step_id
      "on_fail_action": "enum[alarm_stop|alarm_pause|retry|ignore|rollback]",
      "on_fail_next_step": "number|null",     // 失败处理后的下一步
      "duration_ms": "integer|null",         // v1.11 本步时长（毫秒）。要保持多久，时间到了才算成功。null = 没有固定时长，仍按检测或条件完成。不要从步骤名字里猜
      "timeout_ms": "integer",               // 超时时间(ms)，默认5000。最多等多久，超过就报警。不是「要做多久」
      "related_action_id": "number|null",    // 同一台设备的另一步（任何执行机构都能填；连在一起的节点点数只算一次）
      "action_direction": "enum[same|reverse|stop]|null", // v1.9 已关联步骤必填。same=同方向（再次执行），reverse=反方向（复位/返回）。v1.13：伺服、电动推杆还可以是 stop=停止。气缸、阀没有停止。没关联时为 null
      "same_position": "boolean|null",       // v1.9 仅伺服/电动推杆且 same 时有意义。true=同一位置沿用检测；false=换位置自己填；不适用为 null。方向是 stop 时不要问，已经填过的值留着
      "max_retry_count": "integer|null",     // 重试计数器上限（仅 decision 类型用，超次数报警）
      "alarm_tag": "string",                 // 报警内容（v1.5 引入 / v1.6 扩展语义）：内容相同 = 同一条报警，Agent 据此合并；
                                             // 只是参考信息，不要求配 DO 输出点（见 §2.5）。字段名保持 alarm_tag 以兼容旧数据
      "join_mode": "enum[and]|null"          // v1.10 仅汇合为 "and"（全部入线完成才继续）。其它类型是 null
    },

    "notes": "string",                   // 备注

    /* ── 画布坐标（v1.4 新增，编辑器专用）── */
    "canvas": {                          // ⛔ 节点方块在画布上摆的位置，Agent 必须忽略
      "x": "integer|null",               // 为 null = 从未定位过，编辑器按网格自动排布
      "y": "integer|null"
    }
  }
]
```

> `executors[].parameters` 是**开放扩展容器**：只放电气侧需要的信息，气缸留空 `{}` ——
> 缸径 / 行程等机械尺寸不记录，Agent 按 `model` 自行推断（见 `PHASE4-INTEGRATION.md` §五）。

> ⛔ **`canvas` 与电气无关，下游 Agent 必须忽略**：它只是「画布上摆哪儿」，
> 不计入 IO / BOM 统计，也不得作为任何推导依据（如"y 小 = 靠前"这类猜测）。
> 之所以放进工程文件而不是浏览器缓存，是因为布局要跟着工程走（导出 / 导入 / 换电脑）。
> 下游读节点时遇到该键直接跳过即可。

### 2.1 数组化与兼容镜像规则（v1.1）

下游 Agent 必须按下面的规则读取，才能同时正确处理 v1.0 与 v1.1 的数据：

| 规则 | 内容 |
|------|------|
| **权威字段** | `executors[]` / `detections[]`。新代码只读它们。 |
| **镜像字段** | `executor` / `detection` = 数组首元素的副本。**由后端自动维护**，客户端不写。 |
| **写入契约** | 客户端 PUT 时**只传数组**。若只传旧的单对象而不传数组，后端理解为「用这一个替换整个列表」。 |
| **旧数据提升** | 磁盘上只有 `executor` 对象的旧节点，**读接口**现场补成 `executors: [<那一个>]`，**不回写磁盘**。 |
| **旧下游兼容** | 只认 v1.0 的解析器读 `executor.type` / `detection.signal_type` 仍有值 —— 因为镜像始终等于首元素。 |

### 2.2 IO 统计口径（Agent 1 必读）

**按 `executors[]` / `detections[]` 的每个元素计数，不是按节点计数。**

一个节点挂 2 个动作 = 2 个 DO；挂 2 条反馈 = 2 个 DI。v1.0 时代「每节点计 1 个 DO」的规则作废。

**伺服（`type=servo`）和电动推杆（`type=electric_actuator`）例外（v1.7）：** DI/DO 改按 `io_config` 勾选加总，**替换**上面的「每个动作 1 个 DO」，不要两套加在一起。高速点单独标出（脉冲输出、霍尔输入）。细则与三个例子见 `PHASE4-INTEGRATION.md` §3.6。没写 `io_config` 的旧伺服保持 v1.6 口径。

**同一台设备只算一次（v1.8，检测口径 v1.9 收紧）：** `flow.related_action_id` 连在一起的节点是同一台物理设备（连通分量，不是两两配对）。伺服 / 电动推杆把组内各步勾过的点取**并集**，每个点只计一次。气缸 / 阀每一台仍是 1 个 DO。程序以 `core/schema.py` 的 `count_linked_executor_io()` 为准。单个节点上没和别人关联、但挂了多个执行机构时，仍按每个动作各算一台。

**检测 DI（v1.9）：** 已关联且 `action_direction=same`（同方向）时，气缸 / 阀等普通执行机构沿用被关联步骤的检测，本步 `detections[]` **不另计 DI**（数据仍留在节点上，只是不计）。伺服 / 电动推杆还要看 `same_position`：`true` 同样不另计；`false` 自己的检测照计。`action_direction=reverse`（反方向）时检测各计各的。没填 `action_direction` 的旧数据仍按每条检测各计。

**伺服运行方式不占点（v1.12，v1.13 起不再用开关判断成功）：** 旧文件里 `motion.confirm_detection` / `motion.stop_detection` 若还在，留着，**不要拿它们多加 DI，也不要拿它们判断这一步成不成功**。伺服勾过的点（`io_config`）也不要因为填了运行方式而改。没写 `motion` 的旧伺服，点数与 v1.11 相同。

**停止这一步不另占点（v1.13）：** 已关联且 `action_direction=stop` 时，这一步和被关联的那一步是同一台伺服或电动推杆。本步 `detections[]` **不另计 DI**（数据留着）。勾选仍按这一台取并集，不要因为多了「停止」再加一套 DI/DO。气缸、阀没有 `stop`。

**按类型计点（v1.16）：** 吸盘/真空、变频电机、普通电机、加热、步进、振动器，以及 `type` 以 `custom:` 开头的自定义类型，用 `count_executor_io()` 的结果**替换**「每个动作 1 个 DO」，不要两套相加。这些类型还要看信号角色：这一步（或关联到同一台的某一步）是 `actuator_output` 或 `alarm_output` 才计入；其它角色计 0。伺服和电动推杆仍不看信号角色。输送机、阀、指示灯、急停仍是一台 1 个 DO（阀仍计入 `cylinder_valve_do`）。气缸单电控或没写控制方式是 1 个 DO，双电控是 2 个 DO，同样计入 `cylinder_valve_do`。细则见 §2.11。取袋机仍是 DI=6、气缸/阀 DO=3（里面的气缸都是单电控）；流程图 3 仍是 DI=12、DO=6（没有双电控气缸）。

**前置条件推导**：节点的 prerequisite（谁触发了这一步）**从图拓扑中推导**——遍历所有节点，找到 `on_success_next_step == 当前节点ID` 的上游节点。上游节点的 `detections[].signal_alias` 就是触发条件，不需要额外标注字段。

`function` 对应的 DO/DI 方向见上表及 `PHASE4-INTEGRATION.md`。

### 2.3 隐藏配套件不由编辑器录入

空气开关 / 接触器 / 变压器 / 转换开关 / 保险丝 / 继电器 / 端子 这类**隐藏配套件**不出现在 `nodes` 与 `devices` 里，
由 Agent 按训练数据自动补齐（见 `PHASE4-INTEGRATION.md` §4.1）。

### flow 衔接规则

- **汇合（v1.10）**：`type=merge` 的 `flow.join_mode` 固定是 `"and"`。意思是：所有进来的路都做完，才走它的下一步。旧文件没有这个键，读进来时补上，原来的下一步不动。
- **分支（v1.10）**：`type=branch` 不是二选一。`outcomes[]` 里每一条都是同时开始的动作（`action_type` 为 `parallel`）。`on_success_next_step` 和 `on_fail_next_step` 在分支上是空的，**不要**把它们当成唯一下一步。
- **普通步骤**：成功出线最多一条，写在 `on_success_next_step`。编辑器里如果再拉一条成功线，会在中间自动插入一个分支，变成「这一步 → 分支 → 两条同时开始」。
- **判断**：仍是成功一条、失败一条，不插入分支。
- 多条入线到同一个普通步骤，也是要等都到了才进入（和汇合同一个意思）。需要把「等齐」写明白时，用汇合块。
- `on_fail_action` = `alarm_stop` 会跳转到虚拟的 END 节点
- 最后一个 Step 的 `on_success_next_step` 指向 null（隐含 END）
- **同一台设备**：同一台执行机构的多步（气缸伸出/缩回、伺服送袋/回位、电动推杆推出/收回）分几步录入。侧栏选「关联到之前的动作」后写入 `flow.related_action_id`。Agent 用连通分量把连在一起的节点当成**一台**，点数只算一次。⚠️ 不是两两配对：N5 / N10 / N18 都指回同一步时仍是 1 个 DO。
  - v1.8 起**不限执行机构类型**。编辑器只拦两件事：对方还没填执行机构；这一步已经填了另一种类型。
  - 气缸 / 阀：每一台 1 个 DO（N5/N10/N18 = 1 DO，N6/N22 = 1 DO）
  - 伺服 / 电动推杆：组内勾选取并集。送袋勾了报警、回位没勾，这台伺服仍算有报警 DI
  - **动作方向（v1.9，v1.13 增加停止）**：已关联的步骤必填 `action_direction`。`same` 同方向（再次执行）：普通执行机构沿用对方检测，DI 不重复计；伺服 / 电动推杆再看 `same_position`，同一位置才沿用。`reverse` 反方向（复位/返回）：检测自己填，DI 各计各的。`stop` 停止：只给伺服、电动推杆。这一步不另占点，不问是否同一位置，也不用再填运行方式。侧栏把用不上的格子收起来，数据不删。
- **同一条报警（v1.5）**：`flow.alarm_tag` 相同的多个节点 = 同一条报警 → Agent 按值合并处理（合并统计与报警文字，触发条件 OR 连起来）。⚠️ 它只是**参考标签**，不代表该节点要占一个 DO 输出点（见 §2.5）

> ⚠️ **v1.2 变更**：`entry_condition` 和 `entry_devices[]` 已从 schema 中移除。前置条件完全从连线拓扑推导。

### 2.4 decision 类型 — 条件判断 + 重试计数（v1.4 新增）

`decision` 节点是一个真正的**菱形判断框**，用于需要"满足→继续 / 不满足→重试"的场景。与 `merge`（圆角矩形）不同：

| | merge | decision |
|---|------|---------|
| **作用** | 多路汇入 = AND 等待 | 单路输入，条件判断后分叉 |
| **出线** | 最多一条 success | success + fail 两条 |
| **计数器** | ❌ | ✅ `max_retry_count` |

```json
{
  "node_id": 12,
  "name": "判断取袋重试次数",
  "type": "decision",
  "function": "status_feedback",
  "detections": [{ /* 气压表检测 */ }],
  "flow": {
    "on_success_next_step": 13,        // 重试 < 3 → 正常流程
    "on_fail_action": "retry",          // 重试分支
    "on_fail_next_step": 5,             // ← 可指回前面任意节点（形成循环）
    "max_retry_count": 3                // ← ≥ 3 次报警
  }
}
```

- `max_retry_count > 0` 时 Agent 生成计数器逻辑（PLC 计数器指令 + 超阈值报警跳转）
- `on_fail_next_step` 可以指向编号更小的节点（实现循环）
- 画布上 "+" 手柄允许拉出两条线：success（绿）/ fail（红）
- 判断块再拉成功线时，仍是盖住原来的那一条，**不会**自动插入分支

### 2.6 分支与汇合（v1.10）

分支表示**同时开始**。汇合表示**全部到齐再继续**。写 PLC 的人靠这两处把「一起动」和「做完再做下一步」分开。

```json
{
  "node_id": 23,
  "name": "延时0.5s",
  "type": "step",
  "flow": { "on_success_next_step": 30 }
}
```

```json
{
  "node_id": 30,
  "name": "分支1",
  "type": "branch",
  "flow": { "on_success_next_step": null, "on_fail_next_step": null, "join_mode": null },
  "outcomes": [
    { "condition": "", "target_node": 24, "action_type": "parallel" },
    { "condition": "", "target_node": 10, "action_type": "parallel" }
  ]
}
```

上面的例子：延时 0.5 秒做完后，「伺服输送送袋子」（#24）和「取袋气缸上升到位」（#10）**一起开始**。下一步在分支的 `outcomes[]` 里，不在 `on_success_next_step`。

```json
{
  "node_id": 3,
  "name": "汇合1",
  "type": "merge",
  "flow": { "join_mode": "and", "on_success_next_step": 4 }
}
```

汇合：每一条进来的路都完成了，才去 #4。

| | 普通步骤 | 分支 | 汇合 | 判断 |
|---|---|---|---|---|
| 成功出线 | 最多 1 条 | 不限条数，同时开始 | 最多 1 条 | 1 条成功 |
| 失败出线 | 可以有 | 没有（拉出去的都是同时开始） | 可以有 | 1 条失败 |
| 下一步看哪里 | `flow.on_success_next_step` | `outcomes[]` 的全部 `target_node` | `flow.on_success_next_step`，且 `join_mode` 为 `and` | 成功 / 失败各一个字段 |
| 再拉一条成功线 | 自动插入分支 | 再加一条同时开始的线 | 自动插入分支 | 盖住原来的成功线 |

### 2.7 本步时长 `flow.duration_ms`（v1.11）

步骤名字里的「2S」「0.5s」只是给人看的字，**不是时间**。写 PLC 时只读 `flow.duration_ms`。名字里有数字、字段是空的，就当没有固定时长，不要自己拆名字。

| | `duration_ms` 本步时长 | `timeout_ms` 超时 |
|---|---|---|
| 问的是 | 要做多久 | 最多等多久 |
| 单位 | 毫秒。编辑器里人填的是秒（0.5 秒存成 500） | 毫秒，默认 5000 |
| 空着 | `null`：这一步仍按检测或条件完成，和 v1.10 一样 | 不留空，默认 5000 |
| 到点之后 | 时间到了，这一步才算成功，然后走下一步 | 超过这个时间还没成功，按 `on_fail_action` 报警 |

```json
{
  "node_id": 6,
  "name": "取袋吸盘动作2S",
  "type": "step",
  "flow": { "duration_ms": 2000, "timeout_ms": 5000, "on_success_next_step": 10 }
}
```

吸盘这一步要保持 2 秒，然后才算做完。5 秒还没做完才报警。名字里的「2S」可以留着，也可以改掉，程序不以名字为准。

```json
{
  "node_id": 23,
  "name": "延时0.5s",
  "type": "step",
  "flow": { "duration_ms": 500, "timeout_ms": 5000 }
}
```

这是纯等待：没有检测时，保持 500 毫秒就算成功。

两个都填了的时候：

1. 先按本步时长保持。时长应当小于或等于超时。
2. 这一步还有检测或条件时：时长走完，并且检测或条件也满足，才算成功。检测提前到了，也要等时长走完。时长走完了检测还没到，就继续等到超时。
3. 没有检测时：时长走完就算成功。
4. 本步时长比超时还长：到了超时先报警，这一步不能算成功。编辑器会提示，不会自动改这两个数。

判断块不问本步时长。判断是在等条件成不成立，做完的时刻由条件决定；最多等多久仍看超时。汇合、分支、结束也不问。这几类块上如果曾经填过 `duration_ms`，读的时候保留，不要因为界面没显示就删掉。

### 2.8 伺服运行方式 `executors[].motion`（v1.12 起，成功条件 v1.13）

只给 `type=servo` 用。电动推杆、气缸、阀不要读这个键去决定怎么走。没填时**整键省略**（不是一串空值）。旧文件打开后就是这样：运行方式是空的，原来的勾选、方向、时长都还在。

人在面板里选两种走法。数值现在不限范围，单位以后按具体伺服再收紧。

| mode | 人话 | 要填什么 | 这一步怎么算成功 |
|------|------|----------|------------------|
| `position` | 走位置 | `target` 目标位置（数字），`unit` 单位（没写就当 `mm`，人改过就用改过的字），`position_ref`：`absolute` 绝对位置 / `relative` 相对位置 | 伺服驱动器报到位（in-position） |
| `velocity` | 走速度 | `speed` 速度（只是一个数字，**不要自行换算成 mm/s**）。不要再找停止信号 | 伺服按这个速度转起来就成功。它接着转，直到后面有一步 `action_direction=stop` |
| `""` 或没有 `motion` | 还没选 | 不要猜成走位置或走速度 | 和 v1.11 一样，按原来的检测 / 时长完成。不要编一个位置 |

**走位置**：成功 = 伺服自己报到位。一直不到位，用本步已有的 `flow.timeout_ms`，超时后走 `on_fail_action`（报警）。不要另做一套超时。

要「伺服到位，并且一个检测开关也亮」：不要在 `motion` 里再挂一个确认开关。另画一步检测，和这一步伺服一起进一个**汇合**（`type=merge`，`join_mode=and`）。汇合等两边都到了才往下走。只到一边就继续等，等到超时还没齐，走失败。这是用来抓住丢步或撞上的。

**走速度**：这一步在伺服开始按 `speed` 转的时候就成功，然后才走下一步。伺服不停。停下靠后面关联到同一台、方向为 `stop` 的那一步。这一步上没有停止信号。没填速度时不要猜一个速度，也不要因为没有停止信号就判失败。

**旧文件里的 `confirm_detection` / `stop_detection`**：可能还指着本步某条检测。**留着，不要删。** v1.13 起写程序不要读它们：走位置不要等这个开关，走速度不要等这个信号。它们也不另加 DI。界面把这两格藏起来了，藏起来不等于数据没了。

**关联步骤。** 同方向、反方向还按原来的 `same` / `reverse` 和 `same_position` 并点。每一步可以有自己的 `motion`（送袋走到一个位置，回来走到另一个位置）。不要把两步的目标位置并成一个。方向是 `stop` 的那一步见 §2.9：不要再执行它上面留下来的 `motion`。

**信号角色不是「执行动作」**（`function` 不是 `actuator_output`）时，编辑器只提示人去改，**不强制改，也不删 `motion`**。写 PLC 时 `motion` 仍然要读。角色不对，留给审核的人改成执行动作，不要自己改文件里的 `function`。

界面把这一块藏起来时（汇合 / 分支 / 结束，方向选了停止，或这一步已经不是伺服），`motion` 原样留在执行器上。不要因为界面没有这一栏就把数删掉。换回来后还要用。

```json
{
  "type": "servo",
  "motion": {
    "mode": "velocity",
    "target": null,
    "unit": "",
    "position_ref": null,
    "speed": 20,
    "confirm_detection": null,
    "stop_detection": null
  }
}
```

人先填过位置、又改成走速度时，`target` 这些数还留着，只是当前以 `mode` 为准。写程序只执行当前 `mode`，不要把留下来的另一组数也跑一遍。旧的确认开关、停止信号也是留下来的数，不要跑。

### 2.9 停止 `flow.action_direction = "stop"`（v1.13）

已关联的步骤（`related_action_id` 有值）里，伺服（`servo`）和电动推杆（`electric_actuator`）的动作方向多一个 `stop`。气缸、阀、以及别的普通执行机构**没有**这个值，不要自己补。

例子：一步叫「伺服送袋停止」，`related_action_id` 指向「伺服输送送袋子」，`action_direction` 是 `"stop"`。两步是同一台伺服。

| 要做的事 | 怎么做 |
|----------|--------|
| 认台 | 仍用 `related_action_id` 连通。停止步不是另一台 |
| 点数 | 停止步 **不另加** DI/DO。它自己的 `detections[]` 不计。勾选与被关联的那一步并成一套 |
| 是否同一位置 | 不问。`same_position` 若已有 true/false，留着，不要改成 false，也不要拿它决定停不停 |
| 运行方式 | 停止步不用再填 `motion`。上面若还留着以前的位置或速度，**不要按那个再走一遍**。这一步的命令是停 |
| 走速度怎么结束 | 前面那步 `mode=velocity` 在转起来时已经成功。伺服一直转到这个 `stop` 步，这里发停止 |
| 电动推杆 | 同样是停这台，不新占伸出/缩回以外的点。用已经计过的那两个输出让它停，不要再加一个「停止输出」 |

界面会收起：是否同一位置、运行方式、执行机构、检测。收起时不要清空这些字段。

### 2.10 检测类型与按类型字段（v1.14）

检测元件才记录这些。执行器下拉里不再放温控表、气压表、光电传感器。指示灯和急停仍是执行器，本版不动。

| 存进 `type` 的值 | 界面上叫 | 多出来的字段（可空） |
|------------------|----------|----------------------|
| `磁性开关` | 磁性开关 | 无。型号以后按气缸查 |
| `光电传感器` | 光电传感器 | `photo_method`（对射 / 漫反射 / 反射板 / 背景抑制 / 其他）、`detect_distance` |
| `接近开关` | 接近开关 | `detect_distance`、`sensor_size`（如 M8 / M12 / M18） |
| `压力` | 压力 / 真空 | `pressure_sign`（正压 / 负压）、`pressure_form`（开关 / 带显示的表）、`range_text` |
| `温度` | 温度 | `temp_sensor_kind`（K / J / PT100 …） |
| `称重` | 称重 | `range_text`、`sensor_count`、`weigh_readout`（仪表 / 模块） |
| `料位` | 料位 | `level_method`（阻旋 / 电容 / 音叉 / 其他） |
| `编码器` | 编码器 | `pulses_per_rev` |

每种类型都有 `measured_object`（被测物，自由文本）。跟当前类型无关的那些键写成空串，不要删键。开关量输出默认 **NPN**，不要给每条检测再加 NPN/PNP 字段。

`flow.entry_devices[]` 用同一套字段（没有 `device_id`）。界面已不编辑这份列表，读入时仍要迁移、不能丢。

### 2.11 执行器类型与点数（v1.16）

下拉里现在是：气缸、伺服、电动推杆、吸盘/真空、变频电机、普通电机、加热、步进、振动器、输送机，再加上用户自己建的类型。`阀`（`valve`）、`指示灯`（`indicator`）、`急停`（`emergency_stop`）不再出现在下拉里。旧文件里这三种类型**不要改写成别的类型**，点数和 v1.14 相同：每台在执行动作或报警指示时 1 个 DO，阀仍算进 `cylinder_valve_do`。

`device_id` 仍留在执行器和检测上。编辑器不再提供「引用器件」下拉。同一台设备跨步骤关联，继续只用 `flow.related_action_id`。读入、保存都不要把已有的 `device_id` 清掉。

新字段写在可选的 `executors[].spec`。空的不要写出这个键。界面按类型藏起来的键留着，不要因为换了类型就删。自定义类型在这一步填的值写在可选的 `fields`（执行器和检测都有），空则省略。`parameters` 仍是开放袋，已知类型的卡片不显示它，已有内容保留。

自定义类型不放进某个工程。全项目共用 `data/type_library.json`（`GET/POST/PUT/DELETE /api/type-library`）。一条类型有 `id`、`name`、`fields`（`label` + `kind=text|number|select`，select 带 `options`）。执行器还可以有 `di` / `do`。选中后，节点上的 `type` 写成 `custom:<id>`，并把当时的 `di`/`do`/`name` 抄到该执行器的 `spec.custom_di` / `spec.custom_do` / `spec.type_name`。计数只看节点上的 spec，不读类型库文件。

| `type` | 什么时候计 | DI | DO |
|--------|------------|----|----|
| `cylinder` | 执行动作或报警指示 | 0（到位检测走 `detections[]`） | 单电控或没写 = 1，双电控 = 2。计入 `cylinder_valve_do` |
| `conveyor` | 同上 | 0 | 1 |
| `valve` / `indicator` / `emergency_stop` | 同上。旧数据，下拉不再提供 | 0 | 1。只有阀计入 `cylinder_valve_do` |
| `servo` | 不看信号角色。口径与 v1.7 / v1.13 相同 | 按 `io_config` | 按 `io_config`。型号栏只是改名叫「驱动器型号」，没有功率 |
| `electric_actuator` | 不看信号角色 | 见下 | 见下 |
| `vacuum` | 执行动作或报警指示。关联的几步只计一次，勾选取或 | 真空检测勾上 +1，否则 0。这是执行器上的勾选，不要再为它建一条检测，避免算两次 | 吸合 1，破真空阀勾上再 +1 |
| `vfd` | 同上 | 故障信号勾上 +1 | 调速方式 = 通讯 → 0。否则单向 1、正反转 2；多段速端子再 +2（三段速两个端子）。模拟量不占数字点（没有 AO 计数） |
| `motor` | 同上 | 热继电器勾上 +1 | 单向 1 个接触器，正反转 2 |
| `heater` | 同上 | 温度到达信号勾上 +1。判断或状态反馈关联到这台加热时，不再为等待另加 DI，也不必再挂一条温控表检测 | 控温方式 = 温控表 → 0（表自己投切固态继电器）。PLC 或没选 → 1（PLC 驱动固态继电器）。功率、电压不计点 |
| `stepper` | 同上。关联只计一次 | 原点勾上 +1 | 2，其中 1 个是高速脉冲 DO（脉冲 + 方向），不要再加 1 个普通 DO |
| `vibrator` | 同上 | 0 | 1。调速不另占数字点 |
| `custom:…` | 同上。关联只计一次，组内取 `custom_di` / `custom_do` 的最大值 | `spec.custom_di`，没写 = 0 | `spec.custom_do`，没写 = 1。写成 0 就是 0 |

电动推杆的 `spec.actuator_mode`：

| 值 | 计入的勾选 |
|----|------------|
| 没写 / 空字符串 | 和 v1.7 一样：霍尔 1、霍尔 2（高速 DI），伸出、缩回（DO）。旧文件不要因为没填控制方式就被当成 0 点 |
| `comm` 通讯 | 上面这些勾选都不计（勾选本身留着）。这一台是 0 |
| `pulse` 脉冲 | 原点 DI、发脉冲（高速 DO）、方向 DO。留下的霍尔和伸出/缩回不计 |
| `discrete` 开关量 | 与没写时相同：霍尔 + 伸出/缩回 |

关联成同一台时：布尔勾选取或。`actuator_mode` 只有组里**每一步都写了**才生效，优先级 开关量 > 脉冲 > 通讯；有一步是空的，整台仍按旧的霍尔口径，避免把旧文件的点清成 0。变频的调速方式：有一步是多段速就按多段速，否则有模拟量按模拟量，否则全是通讯才按通讯。方向有一步是正反转就按正反转。加热要**全部**是温控表才按 0 DO，有一步是 PLC 就按 1 DO，都没写也是 1 DO。

**气缸 A 端 / B 端。** `spec.end_a_name` 默认「伸出」，`spec.end_b_name` 默认「缩回」，空着就不要写这两个键。界面上的勾选显示成「伸出检测」「缩回检测」，名称改成上升 / 下降后，勾选文字跟着改。勾选后，若这一台（`related_action_id` 连通分量）里还没有对应的磁性开关，就在当前显示执行器卡片的那一步追加一条检测：类型 `磁性开关`，信号类型 `DI常开`，`cylinder_end` = `extend` 或 `retract`。别名前缀优先用器件名，其次用含汉字的型号，再没有才用步骤名，并去掉末尾的方向词；后面接端名称和「到位」。例如器件或步骤是「取袋气缸下降」、A 端名称是「上升」时，新别名是「取袋气缸上升到位」。零件号（如 CDQ2B32-20D）不拿来当前缀。**已经写好的别名在迁移时不要改。** 对得上就不要再追加：`cylinder_end` 相同，或类型是磁性开关且别名以「当前端名称 + 到位」结尾。名称仍是默认时，`下降到位` / `前进到位` / `推出到位` 认成 A 端，`上升到位` / `后退到位` / `收回到位` 认成 B 端。用户把某一端改名为这些词之后，这个词只属于那一端。`缩回到位检测` 这种多出来的字仍然对不上。取消勾选只删带 `cylinder_end` 的那条，手填的磁性开关留着。同一台里每一端只计 1 个 DI。关联步不显示可编辑的检测区，只显示一行灰色只读文字，例如「等待：取袋气缸上升到位（来自气缸 ABC）」。方向下拉同样用端名称。这一步上已经存着的检测留着，不删，也不和同一端再计一次。

**加热的等待。** 判断或信号角色为状态反馈的步骤，可以用 `related_action_id` 指到加热。界面只显示「等待：<加热名>温度到达」，不要求再填一条温控表检测，也不另加 DI。温度到达的那 1 个 DI 只来自加热上的「温度到达信号」。没关联的旧块（例如「温控表温度满足」）保持原样，检测照计。

程序以 `core/schema.py` 的 `count_executor_io()` / `count_linked_executor_io()` 为准，前端 `static/js/executor-io.js` 同一套。

### 2.5 报警内容 `flow.alarm_tag`（v1.5 引入 / v1.6 语义扩展）

**解决的问题**：同一条报警常由多个节点触发（取袋失败、放袋失败都归同一条）。
光靠 `node_id` 和相似的名字，Agent 无法判断这是「同一条报警」还是「两条独立报警」，
只能按节点数各做一套 —— 而它们其实是同一回事。

**做法**：这几个节点都填**同一句话**，Agent 按值分组即可合并。
字段名沿用 `alarm_tag`（不改名，兼容 v1.5 数据），但自 v1.6 起它承载的是**报警内容**：
中文句子（如「取袋气缸下降到位检测出错」）与英文标识（如 `ALM_BAG_PICK`）都合法。

```json
/* 节点 9 */
"flow": { "on_fail_action": "alarm_stop", "alarm_tag": "取袋气缸下降到位检测出错" }
/* 节点 21（节点 9 的副本；手填或复制得到都算） */
"flow": { "on_fail_action": "alarm_stop", "alarm_tag": "取袋气缸下降到位检测出错" }
```
→ Agent 判定为**同一条报警**：合并统计与报警文字，各触发条件用 OR 连起来。

> ⚠️ **它只是一条参考信息，不代表该节点一定要配 DO 输出点。**
> 是否分配报警输出，由节点的**实际信号角色**决定：
> - 信号角色 = `alarm_output`（报警指示 DO）→ **占 1 个物理输出点**（接灯 / 蜂鸣器）
> - 信号角色 = `alarm_notice`（报警提示，v1.6 新增）→ **不占点**，纯参考信息
>
> `alarm_tag` 本身**不作为**「这里必须有一个 DO」的依据。

| 规则 | 内容 |
|------|------|
| **取值为空** | `""` = 未指定，各节点按独立报警处理 |
| **等值即同源** | 只做字符串精确比较（大小写敏感），不做模糊匹配 —— 名字像不像**不作为依据** |
| **不跨工程** | 内容只在同一工程内有效，不需要全局唯一；中英文均可，英文建议大写 + 下划线 |
| **与器件无关** | 它描述的是「报警事件」本身，不是某个器件。报警指示灯这类**物理器件**仍按 §3 器件库登记一次、多节点用同一个 `device_id` 引用 |
| **与 DO 无关** | 填了内容**不等于**这个节点要占一个输出点（见上方 ⚠️）；要占点就把角色选成 `alarm_output` |

**编辑器侧行为（v1.6）**：

1. **露出**：所有**非结构节点**（step / decision）常驻一行「报警内容（可选）」；
   结构节点（merge / branch / end）不显示。填完后下方提示「还有 #x 也是同一条报警」。
   > 旧规则曾是「信号角色 = 报警指示(DO) 或已填过值才显示」，已废弃 ——
   > 实测它对真实数据失效：报警块的信号角色多半是 `other`、内容又是空的，框被藏住就填不进去。
2. **候选来源**（下拉「已用过的 ▾」）= 下面两类之和：
   - 所有**填过内容**的节点（取它的内容值）
   - 所有**信号角色 = `alarm_notice`** 的节点（未填内容时取**节点名**兜底）
   → 保证「标上角色」这一步就等于**把这条报警登记进候选池**，后一个同报警的块打开下拉就有东西可选。
   （v1.5 的候选只有第一类，导致首个报警块不填内容时，后面的块永远选不到东西。）
3. **自动预填**：把信号角色切成 `alarm_notice` 且内容为空时，编辑器用**节点名**预填这一行
   （只预填、不覆盖已有内容，用户可随时改）→ 由同一块复制出的副本天然同名，自动就是同一条报警。
4. **互指提示**：填完后框下提示「还有 #x 也是同一条报警」，方便核对有没有漏填或写错。

> 两条路互不替代：`device_id` 相同解决「同一个器件」，`alarm_tag` 相同解决「同一条报警」。
> 报警文字这类**逻辑**信息 `device_id` 表达不了，必须靠 `alarm_tag`。

---

## 3. 器件库（v1.1 新增 — 编辑器产出，Agent 1-4 消费）

**解决的问题**：同一颗气缸出现在 5 个步骤里，v1.0 时代要在 5 个节点的 `executor` 里各抄一遍参数 ——
抄漏一处就前后不一致，而且「用了几个气缸」这件事没有权威答案。

**做法**：一个物理器件在 `devices[]` 里登记**一次**，节点用 `device_id` 引用它。

```json
"devices": [
  {
    "device_id": "DV-1",                // 后端分配，形如 "DV-<n>"，**一经分配不可修改**
    "category": "enum[field|system]",   // field=现场器件 | system=系统级设备（HMI/PLC）
    "name": "取袋气缸",
    "type": "string",
    "model": "string",
    "quantity": "integer",              // 数量，至少 1
    "parameters": {},
    "control_mode": "string",
    "signal_alias": "string",
    "signal_type": "string",
    "notes": "string"
  }
]
```

### 3.1 两个分类的含义

| category | 含义 | 例子 | 是否出现在流程节点里 |
|----------|------|------|----------------------|
| `field` | 现场器件 —— 参与动作或反馈 | 气缸、伺服、磁性开关、温控表、气压表 | 是，节点引用 |
| `system` | 系统级设备 —— 不属于某个步骤 | HMI 触摸屏、PLC 本体 | 否，只进 BOM |

### 3.2 数量口径（重要）

**`quantity` 是物理数量，不是被引用的次数。**

「取袋气缸」被下降 / 上升两步引用 → 仍 **1 条、quantity = 1** → BOM 算 **1 件**。

### 3.3 节点引用与镜像快照

- 节点存一份镜像快照（type/model/parameters），好处：节点自足，旧解析器不依赖 `devices[]`。
- **权威值在 `devices[]`**。器件被删时，节点 `device_id` 置空、镜像值保留。

---

## 4. 手动补充元件

```json
"manual_additions": [
  {
    "name": "运行指示灯",
    "type": "enum[indicator|emergency_stop|button|speaker|other]",
    "wiring": "string",
    "notes": "string"
  }
]
```

---

## 5. IO分配表（Agent 1产出）

```json
"io_assignments": [
  {
    "signal_name": "string",
    "source_node_id": "number",
    "direction": "enum[DI|DO|AI|AO]",
    "address": "string",
    "component_type": "string",
    "notes": "string"
  }
]
```

### Agent 1的IO分配规则

```
- DI信号按step顺序从X0.0开始分配
- DO信号从Y0.0开始分配
- 每个品牌PLC有各自的地址范围限制
- 模拟量需要单独通道，不在常规DI/DO范围内
- 保留15%余量（见project.plc_io_reservation_di/DO）
```

---

## 6. BOM汇总（Agent 1产出）

### 6.1 输入来源

Agent 1 汇总 BOM 时有**两个来源**：

| 来源 | 取什么 | 件数怎么算 |
|------|--------|-----------|
| `devices[]` | `category=field` 的器件 | **`quantity` 直接求和** |
| `nodes[].executors[]` / `detections[]` | `device_id` 为空但字段有内容的条目 | 每个元素算 **1 件** |

**隐藏配套件**由 Agent 1 按训练数据自动补。

```json
"bom_summary": {
  "generated_at": "ISO8601",
  "total_part_count": "integer",
  "components": {
    "cylinders": [{ "model": "CDQ2B32-20D", "quantity": 2, "source_nodes": [1, 5], "brand": "SMC" }],
    "sensors": [{ "model": "SZY5-S1-A", "quantity": 4, "source_nodes": [1, 2, 3, 5] }],
    "servos": [],
    "valves": [{ "model": "XS4", "quantity": 1, "source_nodes": [1] }],
    "indicators": [],
    "emergency_stops": []
  }
}
```

---

## 7. 绘图指令（Agent 2产出 → 程序DXF渲染器消费）

```json
"drawing_instructions": {
  "format": "enum[A4|A3|A2|custom]",
  "title_block": { "drawing_name": "string", "project_name": "string", "scale": "string", "author": "string", "date": "ISO8601" },
  "layers": [{ "name": "STRONG_LINE", "color": 7, "line_type": "CONTINUOUS" }],
  "elements": [
    { "type": "symbol", "id": "symbol_001", "position": { "x": 100, "y": 200 }, "label": "KA1" },
    { "type": "line", "start": { "x": 100, "y": 210 }, "end": { "x": 100, "y": 250 } }
  ]
}
```

### Agent 2画图规则

```
- 遵循GB/T 4728电气简图用图形符号标准
- 继电器/接触器线圈用矩形框+KA/KM标识
- 触点在同一页面内用同行号标注
- 电源线用粗线，控制线用细线
```

---

## 8. PLC代码框架（Agent 3产出 → 程序文件生成器消费）

```json
"plc_code_frame": {
  "plc_family": "三菱/Mitsubishi FX Series",
  "language": "enum[Ladder|ST|SFC|LD]",
  "structure": {
    "variables": [{"name": "START_BTN", "type": "DI", "address": "X0.0"}],
    "states": [{"state_id": 0, "name": "INIT", "action": "等待启动信号", "transitions": []}],
    "error_handling": [{"trigger": "ANY_STATE_TIMEOUT", "response": "ALARM_STOP"}]
  }
}
```

---

## 9. HMI设计（Agent 4产出 → 程序HMI导出器消费）

```json
"hmi_design": {
  "pages": [{
    "page_id": 1,
    "name": "主画面",
    "widgets": [{"widget_type": "status_display", "label": "挡袋气缸状态", "position": {}}]
  }]
}
```

---

## 导出文件命名约定

- JSON: `{项目名称}_{设备名称}_流程表.json`
- DXF: `{项目名称}_{设备名称}_电气图.dxf`
- PLC代码: `{项目名称}_{设备名称}_程序.st`
- HMI: `{项目名称}_{设备名称}_hmi_config.json`

---

## Schema版本管理

- 新增字段须向后兼容：旧版解析新版时缺失字段用默认值
- 删除字段：旧数据中遗留字段静默忽略，不影响读取
- schema变更需更新本文件并写入git commit message

### 变更记录

| 版本 | 日期 | 变更 |
|------|------|------|
| v1.0 | 2026-09-16 | 首次发布：project / nodes(单 executor+detection) / manual_additions + Agent 1-4 产出字段 |
| v0.3 | 2026-10-05 | 按「程序/Agent 职责」重新组织文档结构，未改数据结构 |
| **v1.1** | **2026-10-06** | ① `executor`/`detection` → **`executors[]`/`detections[]`（数组）** + 兼容镜像<br>② 新增 **`devices[]` 器件库**<br>③ `flow` 新增 `entry_devices[]`<br>④ IO 统计改为「按数组元素计数」<br>⑤ BOM 来源明确为「器件库 + 节点内联」 |
| **v1.2** | **2026-10-07** | ① **删除 `flow.entry_condition`** — 前置条件从连线拓扑推导<br>② **删除 `flow.entry_devices[]`** — 同上<br>③ 保留 `outcomes[]`（画布读取依赖它，后续再迁移）<br>④ **恢复 `operator_action` function 选项** — HMI软触发，语义改为"通讯使能 · 不占物理IO"<br>⑤ **`actuator_output` 允许配 detection** — `{exec:true, detect:true}` |
| **v1.3** | **2026-10-08** | 新增 `flow.related_action_id` — 双向执行机构（如气缸伸出/缩回）用此字段关联同一器件的正反动作，Agent 据此判定只消耗 1 个 DO |
| **v1.4** | **2026-10-12** | ① 新增 **`decision` node type** — 条件判断 + 重试计数菱形框<br>② `flow` 新增 **`max_retry_count`** — 重试上限，超次数报警<br>③ `merge` 从菱形改为圆角矩形，菱形空间留给 decision<br>④ `flow.on_fail_next_step` 可指回前面节点（循环）；decision "+" 手柄支持两条出线（success 绿 / fail 红） |
| **v1.5** | **2026-10-12** | ① 新增 **`flow.alarm_tag` 报警标识** — 多个节点填同一个值 = 同一条报警，Agent 按值合并；⚠️ 2026-10-12 补充：它只是**参考标签**，不代表该节点要配 DO 输出点，是否输出由信号角色 + 器件库决定（见 §2.5）<br>② `related_action_id` 适用范围从 `cylinder` 扩展至 **`valve`** — 吸盘吸住 ↔ 复位破真空由同一只电磁阀控制，共用一个 DO（`RELATED_ACTION_TYPES`）<br>③ 编辑器新增「复制此块」（侧面板按钮 / `Ctrl+D`）：出线不带、`related_action_id` 清空<br>④ 编辑器修正：**名称 / 类型 / 备注 改为自动落库**（原先只有属性面板的「保存」按钮才写盘，改名后刷新会丢）；报警标识区改为**所有非结构节点常驻**（标「可选」）+ 「已用过的 ▾」下拉候选 + 互指提示 |
| **v1.6** | **2026-10-12** | ① 新增信号角色 **`alarm_notice`「报警提示（无 DO）」** — 报警但不占物理输出点，纯参考信息（与 `alarm_output` 只差 IO：一个占点、一个不占）<br>② `flow.alarm_tag` **语义扩展为「报警内容」**（字段名不变，兼容 v1.5）—— 中文句子或英文标识都合法，等值即同一条报警<br>③ 报警候选池扩容：**标了 `alarm_notice` 角色的块自动登记**（未填内容时取节点名兜底），解决「首个报警块不填 → 后面的块下拉永远为空」<br>④ 切到 `alarm_notice` 且内容为空时**自动预填节点名**（可改）→ 由同一块复制出的同名副本自动就是同一条报警 |
| **v1.7** | **2026-10-13** | ① `executors[]` 增加可选 **`io_config`** — 伺服先选 `control_bus=bus\|pulse`，再勾原点/极限/报警/脉冲/方向/清报警；电动推杆 `type=electric_actuator` 勾 1～2 路高速霍尔输入 + 伸出/缩回输出<br>② 这两类的 DI/DO **按勾选加总**，替换「每个动作 1 DO」。高速脉冲 DO、高速霍尔 DI 单独标记<br>③ `control_mode` **保留不删**。没写 `io_config` 且 `control_mode` 含「脉冲」的旧伺服仍算 1 个高速 DO<br>④ 勾选写在流程节点上，不进器件库。本版不做选型 |
| **v1.8** | **2026-10-13** | `flow.related_action_id` **不再限气缸 / 阀**。任何执行机构的多步都能关联成同一台设备。连通分量内：勾选点取并集、每个点只计一次；气缸 / 阀仍是每台 1 个 DO。计数函数 `count_linked_executor_io()`。没关联的两台伺服仍算两台。取袋机 23 节点的气缸/阀 3 DO、DI=6 不变 |
| **v1.9** | **2026-10-13** | 已关联步骤新增 **`flow.action_direction`**（`same` 同方向 / `reverse` 反方向）和 **`flow.same_position`**（仅伺服、电动推杆在同方向时：是否同一位置）。同方向且沿用检测时，本步 `detections[]` 不另计 DI；反方向各计。没填方向的旧数据仍按 v1.8 每条检测各计。侧栏收起信号角色和执行机构，只藏不删。取袋机：#10 反方向、#18 同方向沿用 #5、#22 反方向；DI 仍是 6（这三步本来就没有自己的检测） |
| **v1.10** | **2026-10-13** | ① **分支 = 同时开始**。`outcomes[]` 列出全部目标，`action_type` 为 `parallel`。分支上的 `on_success_next_step` 为空<br>② **普通步骤成功出线仍只有一条**。再拉一条成功线时，编辑器在中间插入分支<br>③ **汇合** `flow.join_mode` 固定 `"and"`：全部入线完成才继续<br>④ **判断**的成功/失败不变<br>⑤ 保存、导出的 `schema_version` 一律写当前版本。打开旧文件时补缺的字段，已有内容保留。取袋机点数不变（DI=6，气缸/阀 DO=3） |
| **v1.11** | **2026-10-14** | ① 新增 **`flow.duration_ms` 本步时长**（毫秒）。这是「要做多久」，时间到了才算成功。`null` = 没有固定时长，仍按检测或条件完成<br>② **`timeout_ms` 仍是超时**：最多等多久，超过就报警。不要把超时当成保持时间<br>③ 两个都填时：先保持时长；时长应 ≤ 超时。时长更长则到了超时先报警，这一步不算成功<br>④ **不要从步骤名字里拆时间**。「取袋吸盘动作2S」「延时0.5s」只是名字<br>⑤ 打开旧文件时 `duration_ms` 补 `null`，已有内容保留。保存仍写当前版本号。点数不变 |
| **v1.12** | **2026-10-14** | ① 伺服执行器增加可选 **`motion`**：走位置（目标位置、绝对/相对、可选到位确认开关）或走速度（速度、必选停止信号）<br>② 开关指向本步已有 `detections[]`（序号 + 别名），**不另加 DI**。伺服勾选点不变<br>③ 没填时不要写出 `motion`。旧文件打开后运行方式是空的，已有内容保留<br>④ 关联、方向、是否同一位置的规则不变。点数不变（取袋机 DI=6、气缸/阀 DO=3；流程图 3 仍是 DI=12、DO=6） |
| **v1.13** | **2026-10-14** | ① 走速度只留速度。转起来这一步就成功，伺服继续转，直到后面关联的 **`action_direction=stop`**<br>② 走位置只看伺服自己报到位。要和检测开关一起确认，用汇合等两边，不要再用确认开关字段<br>③ 伺服、电动推杆的关联方向增加 **`stop`**。停止步不另占 IO，不问是否同一位置，也不用再填运行方式。气缸、阀没有停止<br>④ 旧文件里的 `confirm_detection` / `stop_detection` **留着但不要用**。藏起来不删除。点数不变 |
| **v1.14** | **2026-10-14** | ① 温控表 / 气压表 / 光电传感器从执行器改到检测。指示灯、急停仍是执行器<br>② 检测类型增加称重、料位、编码器。压力同时覆盖压力开关和气压表/真空表；温度覆盖温度传感器和温控表<br>③ 按类型增加可选字段（被测物、检测方式、距离、尺寸、正压/负压、开关或带显示的表、量程、热电偶种类、传感器数量、仪表或模块、每圈脉冲数）。空串允许。输出默认 NPN，不另存字段<br>④ 同一套字段也写在仍留着的 `flow.entry_devices[]` 上。打开旧文件自动迁移，已填的型号和信号别名保留。取袋机点数不变（DI=6，气缸/阀 DO=3）；流程图 3 仍是 DI=12、DO=6 |
| **v1.15** | **2026-10-14** | ① 执行器下拉改为气缸、伺服、电动推杆、吸盘/真空、变频电机、普通电机、加热、步进、振动器、输送机，以及用户自定义类型。阀 / 指示灯 / 急停从下拉拿掉，旧值保留、不改类型、点数不变<br>② 编辑器不再显示「引用器件」。`device_id` 原样保留。同一台仍靠 `related_action_id`<br>③ 可选 `executors[].spec`、`fields`，检测可选 `cylinder_end`、`fields`。空则整键省略<br>④ 气缸可勾伸出/缩回检测，自动加磁性开关且同一台不重复。电动推杆增加控制器型号和控制方式；没写控制方式仍按 v1.7 霍尔口径<br>⑤ 吸盘、变频、普通电机、加热、步进、振动器、自定义类型按 §2.11 计点，并只在执行动作或报警指示时计入。自定义类型存在工程外的 `data/type_library.json`<br>⑥ 取袋机点数不变（DI=6，气缸/阀 DO=3）；流程图 3 仍是 DI=12、DO=6 |
| **v1.16** | **2026-10-14** | ① 气缸增加可选 `spec.end_a_name` / `spec.end_b_name`，默认伸出 / 缩回。勾选和自动别名用这两个名字。已有别名不改写。手填的「上升到位」「下降到位」等按端名称认，避免再加一条<br>② 已关联的气缸步骤不显示可编辑检测，只显示只读「等待：…（来自气缸 …）」。检测数据留着，同一端不重复计 DI<br>③ 气缸双电控 = 2 DO，单电控 = 1，`cylinder_valve_do` 与之相同。阀仍是 1<br>④ 变频多段速在方向输出之外再 +2 DO<br>⑤ 加热增加「温度到达信号」+1 DI。判断或状态反馈可关联到加热，只读显示「等待：<加热名>温度到达」，不另加 DI。旧的「温控表温度满足」不改<br>⑥ 取袋机仍是 DI=6、气缸/阀 DO=3。流程图 3 仍是 DI=12、DO=6（没有双电控气缸） |

### v1.15 → v1.16 迁移规则（下游 Agent 对照）

1. **版本号。** 读入和导出都写成当前版本 `"1.16"`。文件顶上如果还是 `"1.15"` 或更旧，不要因此丢掉已经填过的检测、方向、时长、运行方式、伺服勾选、`device_id`、`spec`。
2. **端名称。** 没有 `end_a_name` / `end_b_name` 就当伸出 / 缩回，不要把默认值写进旧执行器。不要改写已有 `signal_alias`。
3. **认端。** 带 `cylinder_end` 的仍按标记。别名以当前端名称加「到位」结尾的，算这一端。名称还是默认时，`下降到位`、`前进到位`、`推出到位` 算 A 端，`上升到位`、`后退到位`、`收回到位` 算 B 端。不要因为认出来就去改别名。
4. **关联步。** `related_action_id` 有值的气缸步骤，检测区只读。节点上已有的 `detections[]` 留着。同一端只计 1 个 DI。不要为只读的那一行再加一条检测。
5. **气缸 DO。** `control_mode` 为「双电控」计 2，并计入 `cylinder_valve_do`。单电控或空字符串仍是 1。阀不因这句话变成 2。取袋机和流程图 3 里的气缸都是单电控，点数不变。
6. **变频。** `speed_mode=multi` 在单向或正反转的 DO 之外再加 2，不是 1。通讯仍是 0 DO。
7. **加热。** `spec.temp_reached` 为 true 时 +1 DI。没有这个键就是 0。判断或 `function=status_feedback` 且 `related_action_id` 指向加热时，本步检测不另计 DI。没有这根关联的旧温控块，检测照旧计。

### v1.14 → v1.15 迁移规则（下游 Agent 对照）

1. **版本号。** 这一节发布时当前版本是 `"1.15"`。现在以文件顶部为准（目前是 `"1.16"`）。文件顶上如果还是 `"1.14"` 或更旧，不要因此丢掉已经填过的检测、方向、时长、运行方式、伺服勾选、`device_id`。
2. **不要改旧类型。** `valve`、`indicator`、`emergency_stop` 留在执行器上。不要改成气缸或别的新类型。它们的 DO 算法不变。
3. **新键都是可选的。** 旧执行器没有 `spec`、`fields` 就不要补。旧检测没有 `cylinder_end`、`fields` 就不要补。别名不是以 `伸出到位` / `缩回到位` 结尾的磁性开关，不要当成气缸到位检测。
4. **电动推杆。** 没有 `spec.actuator_mode` 的，继续只计霍尔和伸出/缩回。不要因为本版多了「通讯」就把旧推杆计成 0。
5. **气缸到位。** 勾选生成的检测是普通磁性开关 DI，带 `cylinder_end`。同一台（含反方向关联）每种到位只计 1 次。不要把勾选再加一笔 DI，也不要因此改气缸的 1 个 DO。
6. **自定义类型。** 类型定义在 `data/type_library.json`，不在工程 JSON 里。节点上认 `custom:<id>`，点数认该执行器 spec 里抄下来的 `custom_di` / `custom_do`。
7. **点数。** 取袋机仍是 DI=6、气缸/阀 DO=3。流程图 3 仍是 DI=12、DO=6。新类型没出现在这两份数据里，所以这两个基线不变。

### v1.13 → v1.14 迁移规则（下游 Agent 对照）

1. **版本号。** 这一节发布时当前版本是 `"1.14"`。现在以文件顶部为准（目前是 `"1.16"`）。文件顶上如果还是 `"1.13"` 或更旧，不要因此丢掉已经填过的检测、方向、时长、运行方式、伺服勾选。
2. **执行器。** `type` 为 `温控表`、`气压表`、`光电传感器` 的，改挂到本步 `detections[]`，并从 `executors[]` 去掉。型号写入 `part_model`。执行器上若已有信号别名、信号类型，一并带上。检测字段放不下的参数留在 `legacy_executor`，没有内容就不要写这个键。指示灯（`indicator`）、急停（`emergency_stop`）仍留在执行器。
3. **类型对照。** `压力开关` → `压力`，且 `pressure_form` 为空时写成 `开关`。`气压表` → `压力`，形式为空时写成 `带显示的表`，正负压为空时写成 `正压`。`真空表` → `压力`，形式为空时写成 `带显示的表`，正负压为空时写成 `负压`。`温度传感器`、`温控表` → `温度`。已经填过的形式和正负压不要覆盖。`光电传感器`、`磁性开关`、`接近开关` 的类型字符串不变。
4. **字段。** 每条 `detections[]` 和每条 `flow.entry_devices[]` 都带上 §2.10 的键。跟当前类型无关的写成 `""`，不要删键。不要新增 NPN/PNP 字段，输出默认 NPN。
5. **点数。** 取袋机仍是 DI=6、气缸/阀 DO=3。流程图 3 仍是 DI=12、DO=6。原来就在 `detections[]` 里的磁性开关、光电、压力开关只改类型名，计数规则不变。

### v1.12 → v1.13 迁移规则（下游 Agent 对照）

1. **版本号。** 这一节发布时当前版本是 `"1.13"`。现在以文件顶部为准（目前是 `"1.16"`）。文件顶上如果还是 `"1.12"` 或更旧，不要因此丢掉已经填过的运行方式、方向、时长、汇合、出线、伺服勾选。
2. **走位置。** 成功 = 伺服报到位。`confirm_detection` 有值也**不要等它**。要双重确认，看图上的汇合：伺服这一步，加上检测那一步，汇合等齐。
3. **走速度。** 成功 = 已经按 `speed` 转起来。然后伺服继续转。`stop_detection` 有值也**不要等它，不要因为没填它就判失败**。停下看后面 `action_direction` 为 `stop` 的关联步。
4. **新方向 `stop`。** 只出现在伺服、电动推杆的已关联步骤上。它和 `related_action_id` 指向的那一步是同一台。这一步不另加 DI/DO。不要再跑这一步上留下来的 `motion`。气缸、阀的方向仍只有 `same` / `reverse`，不要写成 `stop`。
5. **只藏不删。** `confirm_detection`、`stop_detection`、停止步上的 `same_position` 和 `motion`，界面不显示时也留在 JSON 里。不要把它们改成 `null` 来“清理”。
6. **点数不变。** 取袋机仍是 DI=6、气缸/阀 DO=3。带伺服勾选的那份 29 步流程图仍是 DI=12、DO=6。多一个停止步，只要关联到已有的伺服或电动推杆，点数不加。

### v1.11 → v1.12 迁移规则（下游 Agent 对照）

1. **版本号。** 这一节发布时当前版本是 `"1.12"`。现在的当前版本以文件顶部为准（目前是 `"1.16"`）。文件顶上如果还是 `"1.11"` 或更旧，不要因此丢掉已经填过的时长、方向、汇合、出线、伺服勾选。
2. **新键 `executors[].motion`（可选）。** 没有这个键 = 还没选运行方式。不要补一个目标位置或速度，也不要改 `io_config` / `control_mode`。
3. **怎么走完，只看 `mode`。** `position` 走位置，`velocity` 走速度。成功条件以 §2.8 的 **v1.13** 为准（走位置靠伺服到位，走速度转起来就成功）。超时仍用本步的 `timeout_ms` 和 `on_fail_action`，不要新造一个超时字段。
4. **确认开关和停止信号是 v1.12 的旧字段。** 读到了留着，不要删。从 v1.13 起不要用它们判断成功，也不要为它们新建检测、不要多加 DI。细则见上面的 v1.12 → v1.13。
5. **只藏不删。** 界面没显示运行方式时，已经写下的 `motion` 保留。信号角色不是执行动作时也保留；不要自行把 `function` 改成 `actuator_output`。
6. **关联不变。** `related_action_id` / `action_direction` / `same_position` 的并点规则与 v1.11 相同。每一步的 `motion` 各走各的，不要合并目标位置。
7. **点数不变。** 取袋机仍是 DI=6、气缸/阀 DO=3。带伺服勾选的那份 29 步流程图仍是 DI=12、DO=6。

### v1.10 → v1.11 迁移规则（下游 Agent 对照）

1. **版本号。** 这一节发布时当前版本是 `"1.11"`。现在的当前版本以文件顶部为准（目前是 `"1.16"`）。文件顶上如果还是 `"1.10"` 或更旧，不要因此丢掉已经填过的方向、汇合、出线。
2. **新键 `flow.duration_ms`。** 没有这个键 = `null`，没有固定时长，这一步仍按检测或条件完成。不要根据 `name` 填一个数。`0`、负数、非数字也当成 `null`。
3. **超时不动。** `timeout_ms` 还是报警上限，默认 5000。它不是本步时长。
4. **两个都有数时。** 先保持 `duration_ms`。有检测时，时长走完并且检测满足才成功。没有检测时，时长走完就成功。`duration_ms` 大于 `timeout_ms` 时，到超时先报警，不要把这一步记成成功。
5. **只藏不删。** 判断、汇合、分支、结束的界面不填本步时长。这些块上如果已经有 `duration_ms`，保留。
6. **点数不变。** 本步时长不占 IO。取袋机仍是 DI=6、气缸/阀 DO=3。带「延时0.5s」的那份 29 步流程图仍是 DI=12、DO=6。

### v1.9 → v1.10 迁移规则（下游 Agent 对照）

1. **版本号。** 旧文件顶上可能仍写着 `"1.6"` 或 `"1.9"`，里面却已经有 `action_direction`。读入和导出都改成**当时的当前版本**（v1.10 发布时是 `"1.10"`，现在以文件顶部的版本为准，目前是 `"1.16"`）。不要因为版本号旧就把新字段丢掉，也不要因为版本号新就改写用户填过的方向。
2. **缺的流程字段补默认值。** 没有 `action_direction` 的仍是 `null`（检测按每条各计，和 v1.9 一样）。没有 `same_position` 的是 `null`。没有 `join_mode` 的：汇合补 `"and"`，其它补 `null`。
3. **分支。** `type === "branch"` 时，同时开始的目标 = `outcomes[]` 里每一条的 `target_node`。`action_type` 为 `parallel`。`on_success_next_step` 是空的，不要拿它当唯一下一步。旧分支如果只在 `on_success_next_step` 里写了一个目标，读入时把这个目标收进 `outcomes[]`，字段本身清空。
4. **汇合。** `type === "merge"` 且 `flow.join_mode === "and"`：等所有入线都完成，再走 `on_success_next_step`。
5. **普通步骤和判断。** 下一步仍看 `on_success_next_step` / `on_fail_next_step`。判断的两条线含义不变。
6. **点数不变。** 分支和汇合不占 IO。取袋机仍是 DI=6、气缸/阀 DO=3。

### v1.8 → v1.9 迁移规则（下游 Agent 对照）

1. **新键 `flow.action_direction`。** 已关联（`related_action_id` 非空）的步骤要填：`same` = 同方向（再次执行），`reverse` = 反方向（复位/返回）。v1.13 起伺服 / 电动推杆还可以是 `stop`（见 §2.9）。没关联的步骤是 `null`。旧文件没有这个键 = 还没选，检测仍按每条各计，不要猜一个方向写回去。
2. **新键 `flow.same_position`。** 只在伺服 / 电动推杆、并且方向是 `same` 时有用。`true` = 还在同一位置，沿用被关联步骤的检测；`false` = 换了位置，检测自己填。气缸 / 阀以及还没选方向时是 `null`。藏起这个选项时不要改成 `false`。
3. **DI：同方向且沿用检测，不重复计。** 普通执行机构（不在勾选名单里）方向是 `same` 就跳过本步 `detections[]`。伺服 / 电动推杆要 `same_position === true` 才跳过。反方向不跳过。勾选点（原点、极限、霍尔）仍按并集，和这条检测规则是两笔账。
4. **只藏不删。** 沿用检测时本步的 `detections[]` / `executors[]` 可以还在，计数时跳过检测，不要把数组清空。
5. **取袋机。** #10 取袋气缸上升到位 = `reverse`（相对 #5 下降，是回去）。#18 取袋气缸再次下降 = `same`（再做一次下降，沿用 #5 的到位检测）。#22 取袋吸盘松开袋子相对 #6 取袋吸盘动作 = `reverse`（吸住对松开）。这三步自己的 `detections[]` 都是空的，所以 DI 仍是 6。

### v1.7 → v1.8 迁移规则（下游 Agent 对照）

1. **`related_action_id` 不再看执行机构类型。** 字段名、位置、默认 `null` 都没变。伺服送袋和回接袋位、电动推杆推出和收回，跟气缸伸出/缩回一样，填了这个字段就是同一台。
2. **点数按连通分量，不是两两配对。** A 指 B、C 也指 B（或 C 指 A）→ 三步一台。程序：`count_linked_executor_io(nodes)`。
3. **勾选类取并集。** 伺服、电动推杆把组里各步 `io_config` 里勾上的点合并，同一个键只计一次。送袋勾了伺服报警、回位没勾 → 这台仍有报警 DI。两步都勾满脉冲那一套 → 仍是 3 DI、3 DO（含 1 个高速脉冲 DO），不是 6/6。电动推杆两步关联 → 2 个高速 DI + 2 DO 只算一次。
4. **气缸 / 阀算法不变。** 每一台 1 个 DO。取袋机 N5/N10/N18 = 1 DO，N6/N22 = 1 DO。到位检测仍按每条 `detections[]` 各计，不并进勾选。
5. **没关联的仍各算各的。** 两个都没填 `related_action_id` 的伺服是两台。一个节点上挂了两个执行机构、又没和别的节点关联，仍按每个动作各算一台。
6. **以后新加「一台一个输出」的执行机构不用改关联和合并逻辑。** 只有新的「按勾选计点」类型才要补 `count_executor_io()`（并把它算进勾选类）。

### v1.6 → v1.7 迁移规则（下游 Agent 对照）

1. **新键 `executors[].io_config`（可选）。** 旧节点没有这个键。读的时候缺键就当没配，**不要补一份全 false**，也不要因此改 `control_mode`。
2. **`control_mode` 继续有效。** 伺服上的「脉冲控制」仍表示：还没勾点 → **1 个高速 DO、0 DI**。编辑器打开这种节点会把「脉冲」显示出来，但用户不动勾选就不会把 `io_config` 写进文件。
3. **写出了 `control_bus` 之后只按勾选加总**，不再另加那 1 个 DO。总线三个都勾（原点 + 正向到头 + 反向到头）= 3 DI、0 DO。脉冲勾 2 个极限 + 报警，再勾发脉冲 / 方向 / 清报警 = 3 DI、3 DO，其中发脉冲那 1 个是高速 DO。
4. **新类型 `electric_actuator`（电动推杆）。** 只算勾上的点：2 路霍尔 = 2 个高速 DI，伸出 + 缩回 = 2 DO。没勾 = 0，不要再套「每个动作 1 DO」。
5. **与当前控制方式无关的勾选不计数**（例如总线模式下勾过的发脉冲）。程序统计以 `core/schema.py` 的 `count_executor_io()` 为准，前端 `static/js/executor-io.js` 同一套。
6. **不用迁移脚本。** 取袋机现有节点不改。气缸 / 阀 / 检测元件的数法不变。

### v1.5 → v1.6 迁移规则（下游 Agent 对照）

1. **新增信号角色 `alarm_notice`（报警提示）**：与 `alarm_output` 的**唯一区别是 IO**。
   - `alarm_output` → 占 **1 个 DO**（要接指示灯 / 蜂鸣器）
   - `alarm_notice` → **不占任何物理 IO**，只是「这里有一条报警」的参考信息
   Agent 统计 IO 时**必须跳过** `alarm_notice`（处理方式同 `operator_action`）。
2. **`flow.alarm_tag` 语义扩展为「报警内容」**：字段名与位置不变，v1.5 的中文/英文值**继续有效**，
   仍然只做精确字符串等值比较，非空且相同的多个节点 = 同一条报警。
   ⚠️ 与 v1.5 一致：它**不作为 IO 依据**；要占输出点，靠信号角色 `alarm_output`。
3. **旧数据无需迁移**：没有 `alarm_notice` 角色、`alarm_tag` 为空的数据，行为与 v1.5 完全一致。

### v1.4 → v1.5 迁移规则（下游 Agent 对照）

1. **`flow.alarm_tag`**：新增字段，`""` = 未指定。按值分组：`alarm_tag` 非空且相同的多个节点
   → **同一条报警**，合并统计与报警文字，各触发条件用 OR 合并。
   只做精确字符串比较（大小写敏感）；留空的节点各自独立处理。旧数据无此键 → 视为 `""`，行为与 v1.4 完全一致。
   ⚠️ 别把它当 IO 依据：标了标识**不代表**该节点要占一个 DO 输出点，是否输出由信号角色 + 器件库决定。
2. **`related_action_id` 放宽到 `valve`**：判定规则不变（两个 `actuator_output` 节点互相关联 → 共用 1 个 DO），
   只是现在 `executors[0].type` 是 `valve`（吸盘 / 电磁阀）时也适用。
   遇到 `valve` 节点有 `related_action_id`，按「同一个 DO + 正反两个方向」处理。
3. **其余字段与 v1.4 完全一致**，Agent 侧推导逻辑无需其它改动。

### v1.3 → v1.4 迁移规则（下游 Agent 对照）

1. **新增 `decision` 类型**：`type === 'decision'` 的节点是条件判断框，有一条入线、两条出线。Agent 用它做分支推断和重试计数分析。
2. **`max_retry_count`**：仅在 decision 节点的 flow 中出现。大于 0 时 Agent 应生成计数器逻辑（PLC 计数器指令 + 超阈值报警跳转）。
3. **其余字段与 v1.3 完全一致，Agent 侧推导逻辑无需任何改动**。

### v1.2 → v1.3 迁移规则（下游 Agent 对照）

1. **前置条件**：不再读 `flow.entry_condition` 或 `flow.entry_devices[]`。做 **inverted adjacency list**（反向邻接表），对每个节点找出所有 `on_success_next_step == 其ID` 的上游节点即可。
2. **operator_action**：已从 v1.2 的移除恢复为有效值。语义为"HMI软触发 · 不占物理IO"，Agent 遇到此类函数值的节点跳过 IO 计数。
3. **actuator_output 含 detection**：对 `function="actuator_output"` 的节点，除 `executors[]` 外还要检查 `detections[]` 是否有配套的状态反馈。
4. **双向执行机构**：`flow.related_action_id` 指向同一器件的正向动作节点。**由编辑器侧面板自动填充，下游只读**。Agent 判定规则——找出所有能连通到同一组的 cylinder/valve 节点（分组连通算法），每组消耗 1 个 DO。⚠️ 不是两两配对，多个节点（如 N5/N10/N18）可能属于同一个气缸的不同动作方向，应合并计为 1 DO。

### 兼容镜像退役计划

`executor` / `detection` 镜像字段计划在 **v2.0 移除**。在 v1.x 期间由后端自动维护，客户端不要读、不要写。
