# 电气流程工具 — Part数据库设计

> 建立于: 2026-09-16
> 版本: v0.3（修正 — 增加知识缓存表，支持Agent记忆，2026-10-05）
> ⚠️ **核心警告**：气缸/伺服等型号必须来自企业内部档案库，Agent绝不编造。

---

## 架构概览

系统使用两个 SQLite 数据库：

```
parts.db                          cache.db
┌─────────────────────┐          ┌─────────────────────┐
│ Part库（静态数据）     │          │ 知识缓存（动态增长）    │
│                     │          │                     │
│ cylinders           │          │ knowledge_cache     │
│ sensors             │          │ drawing_templates   │
│ servo_models        │          │ code_snippets       │
│ valve_models        │          │ hmi_templates       │
│ plc_models          │          └─────────────────────┘
│ cylinder_sensor_map │
└─────────────────────┘
```

- **parts.db** = Part库，存放所有元器件的规格数据（基本不变，人工导入维护）
- **cache.db** = 知识缓存，Agent运行中发现的新知识写入这里（越用越多）

---

## parts.db 表结构

### cylinders表（气缸档案）

| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| `id` | INTEGER | PK, AUTOINCREMENT | 自增ID |
| `brand` | TEXT | NOT NULL | 品牌（SMC/PKD/亚德客等） |
| `model` | TEXT | NOT NULL UNIQUE | 完整型号 |
| `type` | TEXT | NOT NULL | 缸类型（标准缸/薄型/带导杆等） |
| `bore_mm` | REAL | NOT NULL | 缸径(mm) |
| `stroke_mm` | INTEGER | NOT NULL | 行程(mm) |
| `sensor_type` | TEXT | NOT NULL | 所需传感器类型 |
| `sensor_mount` | TEXT | NOT NULL | 安装接口（S-M7 / SC5等） |
| `max_pressure_bar` | REAL | DEFAULT 1.0 | 最大工作压力(bar) |
| `speed_mms` | REAL | DEFAULT 500 | 推荐速度(mm/s) |
| `weight_g` | REAL | | 重量(g) |
| `notes` | TEXT | | 备注 |

### sensors表（检测元件档案）

| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| `id` | INTEGER | PK, AUTOINCREMENT | |
| `brand` | TEXT | NOT NULL | |
| `model` | TEXT | NOT NULL UNIQUE | |
| `type` | TEXT | NOT NULL | 磁性开关/光电/电感/电容 |
| `mount_format` | TEXT | NOT NULL | 安装格式（与cylinders.sensor_mount匹配） |
| `voltage` | TEXT | | 工作电压范围 |
| `output_type` | TEXT | | NPN/PNP/NO/NC |
| `switching_distance_mm` | REAL | | 感应距离 |
| `protection_degree` | TEXT | | IP等级 |
| `notes` | TEXT | | 备注 |

### servo_models表（伺服电机档案）

| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| `id` | INTEGER | PK, AUTOINCREMENT | |
| `brand` | TEXT | NOT NULL | 品牌 |
| `series` | TEXT | NOT NULL | 系列名 |
| `model` | TEXT | NOT NULL UNIQUE | 完整型号 |
| `rated_power_w` | INTEGER | NOT NULL | 额定功率(W) |
| `max_torque_nm` | REAL | NOT NULL | 最大扭矩(Nm) |
| `rated_speed_rpm` | INTEGER | NOT NULL | 额定转速(rpm) |
| `encoder_resolution` | INTEGER | NOT NULL | 编码器分辨率 |
| `reducer_type` | TEXT | DEFAULT 'direct' | 减速机类型(直连/齿轮/皮带) |
| `reduction_ratio` | REAL | DEFAULT 1.0 | 减速比 |
| `accuracy_mm_per_mm_travel` | REAL | DEFAULT 0.001 | 定位精度(mm) |
| `notes` | TEXT | | 备注 |

### valve_models表（电磁阀/阀岛档案）

| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| `id` | INTEGER | PK, AUTOINCREMENT | |
| `brand` | TEXT | NOT NULL | |
| `series` | TEXT | NOT NULL | |
| `model` | TEXT | NOT NULL UNIQUE | |
| `port_count` | INTEGER | NOT NULL | 位数/路数 |
| `voltage` | TEXT | NOT NULL | 线圈电压(24V DC / 100V AC等) |
| `current_per_port_ma` | INTEGER | NOT NULL | 单点电流(mA) |
| `suitable_cylinder_types` | TEXT | | 适用气缸类型(JSON字符串) |
| `mount_base` | TEXT | | 安装基板 |
| `communication` | TEXT | DEFAULT 'none' | 通讯方式(无/profibus/ethercat) |
| `notes` | TEXT | | 备注 |

### plc_models表（PLC档案 — Agent选型的关键表）

| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| `id` | INTEGER | PK, AUTOINCREMENT | |
| `brand` | TEXT | NOT NULL | 三菱/西门子/欧姆龙等 |
| `series` | TEXT | NOT NULL | FX/Q/S7/NJ等 |
| `model` | TEXT | NOT NULL UNIQUE | 完整型号 |
| `io_di_max` | INTEGER | NOT NULL | 最大DI点数 |
| `io_do_max` | INTEGER | NOT NULL | 最大DO点数 |
| `io_ai_max` | INTEGER | DEFAULT 0 | 最大AI点数 |
| `io_ao_max` | INTEGER | DEFAULT 0 | 最大AO点数 |
| `axis_support` | INTEGER | DEFAULT 0 | 支持伺服轴数 |
| `pulse_output_hz` | INTEGER | DEFAULT 0 | 脉冲输出最高频率(Hz) |
| `communication_ports` | TEXT | DEFAULT '[]' | 通信口(JSON数组) |
| `power_consumption_w` | REAL | DEFAULT 10 | 功耗(W) |
| `base_unit_price_yuan` | REAL | | 参考价(元) |
| `notes` | TEXT | | 备注 |

### cylinder_sensor_map表（映射关系 — 最关键的查询表）

| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| `id` | INTEGER | PK, AUTOINCREMENT | |
| `sensor_model` | TEXT | NOT NULL | 匹配的传感器型号 |
| `mount_format` | TEXT | NOT NULL | 安装接口(S-M7 / SC5) |
| `applicable_bore_range_min` | REAL | NOT NULL | 适用缸径下限 |
| `applicable_bore_range_max` | REAL | NOT NULL | 适用缸径上限 |
| `confidence` | REAL | DEFAULT 1.0 | 匹配置信度(1.0=确认, 0.8=推测) |
| `source` | TEXT | | 来源（产品手册/工程师经验/企业规范） |

> **映射规则**：不是严格按品牌，而是按**安装接口+缸径范围**。不同品牌的气缸可能用同一款磁性开关。

---

## cache.db 表结构（Agent知识缓存）

### knowledge_cache表（通用知识缓存 — Agent运行中发现的新知识）

| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| `id` | INTEGER | PK, AUTOINCREMENT | |
| `category` | TEXT | NOT NULL | 分类(cylinder/servo/plc/drawing/code/hmi/other) |
| `key` | TEXT | NOT NULL | 检索键(如"SMC-CDQ2B32-20D"或"包装机典型流程") |
| `value_json` | TEXT | NOT NULL | JSON格式的值 |
| `source_hint` | TEXT | | 来源说明（手动录入/Agent推理导出） |
| `created_at` | TEXT | NOT NULL | 创建时间ISO8601 |
| `used_count` | INTEGER | DEFAULT 0 | 被引用次数（用于热度排序） |
| `last_used_at` | TEXT | | 最后使用时间 |

### drawing_templates表（电路画图模板库）

| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| `id` | INTEGER | PK, AUTOINCREMENT | |
| `template_name` | TEXT | NOT NULL | 模板名称（如"继电器控制回路"） |
| `description` | TEXT | | 描述（什么场景用这个模板） |
| `elements_json` | TEXT | NOT NULL | 绘图元素列表(JSON) |
| `reference_drawing_id` | TEXT | | 参考的历史图纸编号 |
| `created_at` | TEXT | NOT NULL | |

### code_snippets表（PLC代码片段模板）

| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| `id` | INTEGER | PK, AUTOINCREMENT | |
| `category` | TEXT | NOT NULL | 分类(error_handling/motion_control/pneumatics/) |
| `pattern_name` | TEXT | NOT NULL | 模式名称（如"气缸伸出-到位检测-超时报警"） |
| `code_template` | TEXT | NOT NULL | 代码模板（含变量占位符） |
| `plc_family` | TEXT | | 适用的PLC系列（空=通用） |
| `example_json_ref` | TEXT | | 关联的典型JSON案例 |
| `usage_count` | INTEGER | DEFAULT 0 | |

### hmi_templates表（HMI页面模板）

| 字段 | 类型 | 约束 | 说明 |
|------|------|------|------|
| `id` | INTEGER | PK, AUTOINCREMENT | |
| `template_name` | TEXT | NOT NULL | 模板名称 |
| `device_type` | TEXT | | 适用设备类型(包装机/贴标机等) |
| `layout_json` | TEXT | NOT NULL | 页面布局定义(JSON) |
| `reference_project` | TEXT | | 参考的历史项目名称 |
| `usage_count` | INTEGER | DEFAULT 0 | |

---

## 查询逻辑

### 选型查询：选了一个气缸 → 自动填充对应传感器

```python
def get_sensor_for_cylinder(bore_mm, sensor_mount):
    """根据缸径和安装接口找传感器"""
    conn = sqlite3.connect("memory/cache.db")  # 先查cache
    result = conn.execute(
        "SELECT * FROM knowledge_cache WHERE category='cylinder_sensor' AND key=? ORDER BY used_count DESC LIMIT 1",
        (f"{bore_mm}_{sensor_mount}",)
    ).fetchone()
    if result:
        return json.loads(result['value_json'])  # 命中缓存
    
    # 未命中 → 查Part库
    conn.close()
    conn = sqlite3.connect("memory/parts.db")
    
    sensor = conn.execute("""
        SELECT model FROM cylinder_sensor_map 
        WHERE mount_format LIKE ? 
        AND applicable_bore_range_min <= ? 
        AND applicable_bore_range_max >= ?
        ORDER BY confidence DESC, id ASC 
        LIMIT 1
    """, (sensor_mount, bore_mm, bore_mm)).fetchone()
    
    if sensor:
        # 新发现的知识可以回写cache
        return {"sensor_model": sensor[0], "auto_matched": True}
    return None
```

### PLC选型查询：统计全部需求 → 反选合适的PLC

```python
def select_plc(di_needed, do_needed, axis_needed, plc_family="all"):
    """根据IO需求和轴数反选PLC型号"""
    conn = sqlite3.connect("memory/parts.db")
    
    query = """
        SELECT * FROM plc_models
        WHERE brand IN (?1) OR ?1 = 'all'
        AND io_di_max >= ? 
        AND io_do_max >= ?
        AND axis_support >= ?
        ORDER BY base_unit_price_yuan ASC
    """
    
    candidates = conn.execute(query, (di_needed, do_needed, axis_needed)).fetchall()
    return [dict(row) for row in candidates]
```

### Agent知识缓存：新元件首次遇到时存入

```python
def cache_new_knowledge(category, key, value_json, source_hint="agent_discovery"):
    """Agent遇到新知识时存入cache.db"""
    conn = sqlite3.connect("memory/cache.db")
    existing = conn.execute(
        "SELECT id FROM knowledge_cache WHERE category=? AND key=?",
        (category, key)
    ).fetchone()
    
    if existing:
        conn.execute(
            "UPDATE knowledge_cache SET used_count += 1, last_used_at = ? WHERE id = ?",
            (datetime.now().isoformat(), existing['id'])
        )
    else:
        conn.execute(
            "INSERT INTO knowledge_cache (category, key, value_json, source_hint, created_at, used_count) VALUES (?, ?, ?, ?, ?, 0)",
            (category, key, value_json, source_hint, datetime.now().isoformat())
        )
    conn.commit()
```

---

## 数据导入

**V1不做批量导入功能**，先用 DB Browser for SQLite 手动建库、填入示例数据。

后续可扩展：
- Excel批量导入（解析品牌+型号+规格→自动建表）
- 前端管理界面（方便维护人员添加新零件）

---

## Schema版本管理

同 `docs/SCHEMA.md` — schema变更需向后兼容且更新本文档。
