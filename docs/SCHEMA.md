# 电气流程工具 — JSON Schema 定义

> 建立于: 2026-09-16
> 说明：这是整条工作流的**核心契约**——机械人员的口述最终落盘为这个结构，所有下游Agent从这里取数据。

---

## 顶层结构

```json
{
  "project": { ... },
  "steps": [ ... ],
  "bom_summary": { ... }
}
```

---

## 1. 项目信息

```json
{
  "project": {
    "name": "string",          // 项目名称（必填）
    "equipment_name": "string", // 设备名称（必填）
    "description": "string",    // 设备描述（选填）
    "created_by": "string",     // 创建者（机械人员姓名，自动记录）
    "created_at": "string"      // 时间戳 ISO8601
  }
}
```

---

## 2. 步骤列表（核心数据）

每个Step代表一个设备动作节点，包含执行器、检测、衔接三个维度：

```json
"steps": [
  {
    "step_id": 1,              // 序号（从1开始递增）
    "name": "string",          // 动作名称（如"推料气缸伸出"）
    "executor": {
      "type": "enum[cylinder|servo|conveyor|other]",
      "model": "string",       // 型号（从Part库下拉选）
      "parameters": {}         // 参数（按类型不同而不同）
    },
    "detection": {
      "method": "string",      // 检测方式（如"磁性开关"）
      "part_model": "string",  // 检测元件型号（由工具根据executor.type+model自动匹配）
      "signal_alias": "string" // 信号别名（如"到位检测A1"）
    },
    "flow": {
      "on_success_next_step": "number|null",  // 成功→下一步step_id
      "on_fail_action": "enum[alarm|retry|rollback|ignore]",
      "on_fail_next_step": "number|null"      // 失败处理后的下一步
    },
    "notes": "string"          // 备注
  }
]
```

### executor.parameters 按类型的字段

| type | 必含参数 |
|------|---------|
| `cylinder` | `stroke_mm`（行程）, `bore_mm`（缸径） |
| `servo` | `distance_mm`（位移距离）, `speed_mms`（速度mm/s） |
| `conveyor` | `speed_mms`（速度） |
| `other` | 自由扩展 |

### flow.on_fail_action 说明

- `alarm` → 报警停机
- `retry` → 重试一次，再失败则报警
- `rollback` → 退回上一个步骤
- `ignore` → 忽略失败继续走（不常见但需要）

### flow 衔接规则

- 最后一个Step的 `on_success_next_step` 必须为 `null`（或指向一个虚拟的END节点）
- Step之间可以并行（同一父步可分出多个子步骤）— **V1暂不支持并行，只支持顺序链**

---

## 3. BOM汇总

由工具根据步骤自动计算生成（用户不需要手动编辑）：

```json
{
  "bom_summary": {
    "cylinders": [
      { "model": "CDQ2B32-20D", "quantity": 2, "source_steps": [1, 5] }
    ],
    "sensors": [
      { "model": "SZY5-S1-A", "quantity": 4, "source_steps": [1, 2, 3, 5], "note": "自动关联的磁性开关" }
    ],
    "servos": [],
    "total_part_count": 6
  }
}
```

---

## 下游Agent使用约定

### 选型Agent读什么

```python
# 读取所有步骤的执行器和检测元件
for step in data.steps:
    cylinder = step.executor.model  # 查Part库
    sensor = step.detection.part_model  # 已自动填充
    
# 统计BOM
bom = data.bom_summary  # 直接输出采购清单
```

### IO分配Agent读什么

```python
# 为每个检测信号分配PLC输入地址
for i, step in enumerate(data.steps):
    step.io_input = f"X{i}.0"  # 按步骤顺序分配
    # 如果是伺服/气缸带位置反馈，也分配IO

# 为每个执行器分配输出地址
for i, step in enumerate(data.steps):
    step.io_output = f"Y{i}.0"  # 控制线圈/使能
```

### PLC编程Agent读什么

```python
# 构建流程控制图
for step in data.steps:
    # 正常路径
    next_step = get_step(step.flow.on_success_next_step)
    
    # 异常路径
    if step.flow.on_fail_action == "alarm":
        add_alarm_state()
    elif step.flow.on_fail_action == "retry":
        add_retry_subroutine()
```

---

## 导出文件命名约定

- JSON: `{项目名称}_{设备名称}_流程表.json`
- HTML流程图: `{项目名称}_{设备名称}_流程图.html`
- 文件名中不包含特殊字符（中文、空格、符号均允许）

---

## Schema版本管理

- 首次发布标记为 v1.0
- 后续修改需维护向后兼容性（新增字段不能影响旧版下游解析）
- schema变更需更新本文件并写入git commit message
