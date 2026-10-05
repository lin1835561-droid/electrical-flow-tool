# 电气流程工具 — JSON Schema 定义

> 建立于: 2026-09-16
> 版本: v0.3（修正 — 按程序/Agent职责重新组织，2026-10-05）
> 说明：这是整条工作流的**核心契约**。流程图编辑器输出这个结构，Agent 1-4从这里读取各自需要的字段子集并增强它。

---

## 数据流转规则

| 阶段 | 写入者 | 读者 | 说明 |
|------|--------|------|------|
| `project` | 编辑器(程序) | Agent 1-4 | 项目名称、PLC型号等 |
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
  "schema_version": "1.0",
  "project": { ... },
  "nodes": [ ... ],
  "manual_additions": [ ... ],
  "io_assignments": [ ... ],       // Agent 1写入
  "bom_summary": { ... },          // Agent 1写入
  "drawing_instructions": [ ... ], // Agent 2写入
  "plc_code_frame": { ... },       // Agent 3写入
  "hmi_design": { ... }            // Agent 4写入
}
```

---

## 1. 项目信息

```json
{
  "schema_version": "1.0",              // 版本号（必填）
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

每个Node代表一个设备动作节点，包含执行器、检测、衔接三个维度：

```json
"nodes": [
  {
    "node_id": 1,                       // 序号（从1开始递增，编辑器管理）
    "name": "string",                   // 动作名称（如"挡袋气缸伸出到位"）
    "type": "enum[step|merge|branch|end]", // 节点类型（step=普通步, merge=汇合, branch=分支, end=结束）
    
    "executor": {
      "type": "enum[cylinder|servo|conveyor|valve|indicator|other]",
      "model": "string",               // 型号（从Part库下拉选，编辑器可预填）
      "parameters": {},                 // 参数（按类型不同而不同）
      "control_mode": "enum[单电控|双电控]" // 仅cylinder适用
    },
    
    "detection": {
      "type": "string",                 // 检测方式（如"磁性开关"）
      "part_model": "string",           // 检测元件型号（Agent1根据executor.type+model自动匹配）
      "signal_alias": "string",         // 信号别名（如"DS-B-下降"）
      "signal_type": "enum[DI常开|DI常闭|DI模拟量]" // 信号类型
    },
    
    "flow": {
      "entry_condition": "string",      // 进入条件（连线上标注的条件信号）
      "on_success_next_step": "number|null",  // 成功→下一步step_id
      "on_fail_action": "enum[alarm_stop|alarm_pause|retry|ignore|rollback]",
      "on_fail_next_step": "number|null",     // 失败处理后的下一步（null表示跳转END或报警等待人工）
      "timeout_ms": "integer"           // 超时时间(ms)，默认5000
    },
    
    "notes": "string"                   // 备注
  }
]
```

### executor.parameters 按类型的字段

| type | 必含参数 |
|------|---------|
| `cylinder` | `stroke_mm`（行程）, `bore_mm`（缸径） |
| `servo` | `distance_mm`（位移距离）, `speed_mms`（速度mm/s）, `accuracy_mm`（定位精度） |
| `conveyor` | `speed_mms`（速度）, `width_mm`（带宽） |
| `valve` | `port_count`（阀岛位数）, `voltage`（线圈电压） |
| `indicator` | `color`, `voltage` |
| `emergency_stop` | `contacts`, `wiring`（常闭） |
| `other` | 自由扩展 |

### flow 衔接规则

- `entry_condition` = 连线上标注的前置触发条件
- 多条入线到同一节点 = AND关系（所有前置完成才进入此步）
- `on_fail_action` = `alarm_stop` 会跳转到虚拟的 END 节点
- 最后一个Step的 `on_success_next_step` 指向 null（隐含END）

---

## 3. 手动补充元件

```json
"manual_additions": [
  {
    "name": "运行指示灯",
    "type": "enum[indicator|emergency_stop|button|speaker|other]",
    "wiring": "string",                 // 接线方式（如"DO" / "DI常闭"）
    "notes": "string"
  }
]
```

---

## 4. IO分配表（Agent 1产出）

```json
"io_assignments": [
  {
    "signal_name": "string",            // 信号名（来自节点的signal_alias）
    "source_node_id": "number",         // 来源节点ID
    "direction": "enum[DI|DO|AI|AO]",   // 输入/输出
    "address": "string",                // PLC地址（如"X0.0" / "Y0.0"）
    "component_type": "string",         // 元件类型（sensor/actuator/etc）
    "notes": "string"                   // 备注
  }
]
```

### Agent 1的IO分配规则注入System Prompt

```
- DI信号按step顺序从X0.0开始分配
- DO信号从Y0.0开始分配
- 每个品牌PLC有各自的地址范围限制（三菱FX/Q系列、西门子S7-1200、欧姆龙NJ/NX）
- 模拟量需要单独通道，不在常规DI/DO范围内
- 保留15%余量（见project.plc_io_reservation_di/DO）
```

---

## 5. BOM汇总（Agent 1产出）

```json
"bom_summary": {
  "generated_at": "ISO8601",
  "total_part_count": "integer",        // 元件总数
  "components": {
    "cylinders": [
      { "model": "CDQ2B32-20D", "quantity": 2, "source_nodes": [1, 5], "brand": "SMC" }
    ],
    "sensors": [
      { "model": "SZY5-S1-A", "quantity": 4, "source_nodes": [1, 2, 3, 5], "note": "自动关联的磁性开关" }
    ],
    "servos": [],
    "valves": [
      { "model": " XS4", "quantity": 1, "source_nodes": [1] }
    ],
    "indicators": [],
    "emergency_stops": []
  }
}
```

---

## 6. 绘图指令（Agent 2产出 → 程序DXF渲染器消费）

```json
"drawing_instructions": {
  "format": "enum[A4|A3|A2|custom]",
  "title_block": {
    "drawing_name": "string",
    "project_name": "string",
    "scale": "string",
    "author": "string",
    "date": "ISO8601"
  },
  "layers": [                          // DXF图层定义
    { "name": "STRONG_LINE", "color": 7, "line_type": "CONTINUOUS" },
    { "name": "TEXT", "color": 0, "line_type": "CONTINUOUS" }
  ],
  "elements": [                         // 绘图元素列表
    {
      "type": "symbol",                // element类型：symbol/line/text/review/arrows
      "id": "symbol_001",
      "component_type": "relay_coil",  // 电气符号类型
      "position": { "x": 100, "y": 200 },
      "rotation": 0,
      "label": "KA1",
      "attributes": {}
    },
    {
      "type": "line",
      "start": { "x": 100, "y": 210 },
      "end": { "x": 100, "y": 250 },
      "layer": "strong_line",
      "wire_number": "L1"
    }
  ]
}
```

### Agent 2的画图规则注入System Prompt

```
- 遵循GB/T 4728电气简图用图形符号标准
- 继电器/接触器线圈用矩形框+KA/KM标识
- 触点在同一页面内用同行号标注
- 电源线用粗线，控制线用细线
- 按照企业历史图纸风格绘制（few-shot示例在Knowledge Base中）
```

---

## 7. PLC代码框架（Agent 3产出 → 程序文件生成器消费）

```json
"plc_code_frame": {
  "plc_family": "三菱/Mitsubishi FX Series",
  "language": "enum[Ladder|ST|SFC|LD]", // 编程语言
  "structure": {
    "variables": [                     // 变量声明块
      { "name": "START_BTN", "type": "DI", "address": "X0.0" },
      { "name": "STOP_BTN", "type": "DI", "address": "X0.1" },
      { "name": "CYL_A_EXT", "type": "DO", "address": "Y0.0" },
      { "name": "CYL_A_EXT_SENSOR", "type": "DI", "address": "X1.0" }
    ],
    "states": [                        // 状态机定义
      {
        "state_id": 0,
        "name": "INIT",
        "action": "等待启动信号",
        "transitions": [
          { "condition": "START pressed", "next_state": 1, "action": "none" }
        ]
      },
      {
        "state_id": 1,
        "name": "STEP1_EXTEND",
        "action": "CYL_A_EXT = ON",
        "transitions": [
          { "condition": "CYL_A_EXT_SENSOR ON", "next_state": 2, "action": "CYL_A_EXT = OFF" },
          { "condition": "TIMEOUT", "next_state": 99, "action": "ALARM_STOP" }
        ]
      }
    ],
    "error_handling": [                // 全局异常处理
      { "trigger": "ANY_STATE_TIMEOUT", "response": "ALARM_STOP + HOLD_POSITION" },
      { "trigger": "EMERGENCY_STOP", "response": "ALL_OUTPUTS_OFF + ALARM_LATCH" }
    ]
  }
}
```

---

## 8. HMI设计（Agent 4产出 → 程序HMI导出器消费）

```json
"hmi_design": {
  "pages": [
    {
      "page_id": 1,
      "name": "主画面",
      "layout": "grid",
      "widgets": [
        {
          "widget_type": "status_display",
          "label": "挡袋气缸状态",
          "bound_signal": "DS-B-下降",
          "address": "X1.0",
          "position": { "x": 50, "y": 30, "w": 200, "h": 60 }
        },
        {
          "widget_type": "start_stop_button",
          "label": "启动",
          "bound_signal": "启动按钮",
          "position": { "x": 50, "y": 120, "w": 120, "h": 60 }
        }
      ]
    }
  ]
}
```

---

## 导出文件命名约定

- JSON: `{项目名称}_{设备名称}_流程表.json`
- DXF: `{项目名称}_{设备名称}_电气图.dxf`
- PLC代码: `{项目名称}_{设备名称}_程序.st`
- HMI: `{项目名称}_{设备名称}_hmi_config.json`
- 文件名中不包含特殊字符（中文、空格允许）

---

## Schema版本管理

- 首次发布标记为 v1.0
- 后续修改需维护向后兼容性（新增字段不能影响旧版下游解析）
- schema变更需更新本文件并写入git commit message
- 兼容检查规则：旧版JSON解析新版时，缺失的字段使用默认值；新版JSON解析旧版时，缺失的可选字段置空
