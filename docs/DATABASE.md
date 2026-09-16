# 电气流程工具 — Part数据库设计

> 建立于: 2026-09-16
> ⚠️ **核心警告**：气缸/伺服等型号必须来自企业内部档案库，AI绝不编造。

---

## 数据结构

### cylinders表（气缸档案）

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增ID |
| `brand` | TEXT NOT NULL | 品牌（SMC/PKD/亚德客等） |
| `model` | TEXT NOT NULL UNIQUE | 完整型号 |
| `type` | TEXT NOT NULL | 缸类型（标准缸/薄型/带导杆等） |
| `bore_mm` | REAL NOT NULL | 缸径(mm) |
| `stroke_mm` | INTEGER NOT NULL | 行程(mm) |
| `sensor_type` | TEXT NOT NULL | 所需传感器类型（如"磁性开关"） |
| `sensor_mount` | TEXT NOT NULL | 安装方式（如"S-M7"） |
| `notes` | TEXT | 备注 |

### sensors表（检测元件档案）

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER PK | 自增ID |
| `brand` | TEXT NOT NULL | 品牌 |
| `model` | TEXT NOT NULL UNIQUE | 完整型号 |
| `type` | TEXT NOT NULL | 类型（磁性开关/光电/电感/电容） |
| `mount_format` | TEXT NOT NULL | 安装格式（与cylinders.sensor_mount匹配） |
| `voltage` | TEXT | 工作电压范围 |
| `output_type` | TEXT | 输出类型（NPN/PNP） |
| `notes` | TEXT | 备注 |

### cylinder_sensor_map表（映射关系）— **最关键的表**

| 字段 | 类型 | 说明 |
|------|------|------|
| `cylinder_brand` | TEXT NOT NULL | 气缸品牌 |
| `cylinder_bore` | REAL NOT NULL | 气缸缸径 |
| `sensor_model` | TEXT NOT NULL | 匹配的传感器型号 |
| `confidence` | REAL DEFAULT 1.0 | 匹配置信度 |
| `source` | TEXT | 来源（产品手册/工程师经验） |

> **映射规则**：不是严格按品牌，而是按**安装接口**。不同品牌的气缸可能用同一款磁性开关。

---

## 示例数据（开发占位，需替换为企业真实数据）

```sql
-- 气缸示例
INSERT INTO cylinders VALUES (1, 'SMC', 'CDQ2B32-20D', '标准缸', 32, 20, '磁性开关', 'S-M7');
INSERT INTO cylinders VALUES (2, 'SMC', 'CDQ2B40-50D', '标准缸', 40, 50, '磁性开关', 'S-M7');
INSERT INTO cylinders VALUES (3, 'PKD', 'SDR32-50', '薄型气缸', 32, 50, '磁性开关', 'SC5');

-- 传感器示例
INSERT INTO sensors VALUES (1, 'SMC', 'SZY5-S1-A', '磁性开关', 'S-M7', 'DC12-24V', 'NPN NO');
INSERT INTO sensors VALUES (2, 'SMC', 'SZM5-K20', '磁性开关', 'S-M7', 'AC/DC', 'NPN/PNP');
INSERT INTO sensors VALUES (3, 'SMC', 'SZW5-F2A', '磁性开关', 'SC5', 'DC12-24V', 'NPN NO');

-- 映射示例（按缸径+安装接口匹配）
INSERT INTO cylinder_sensor_map VALUES ('SMC', 32, 'SZY5-S1-A', 1.0, '产品手册');
INSERT INTO cylinder_sensor_map VALUES ('SMC', 40, 'SZY5-S1-A', 1.0, '产品手册');
INSERT INTO cylinder_sensor_map VALUES ('PKD', 32, 'SZW5-F2A', 1.0, '产品手册');
```

---

## 查询逻辑

工具的核心查询：**用户选了一个气缸 → 自动填充对应传感器**

```python
def get_sensor_for_cylinder(cylinder_bore, sensor_mount):
    """根据缸径和安装接口找传感器"""
    conn = sqlite3.connect("data/parts.db")
    result = conn.execute(
        "SELECT sensor_model FROM cylinder_sensor_map "
        "WHERE cylinder_bore = ? AND sensor_mount LIKE ?",
        (cylinder_bore, f"%{sensor_mount}%")
    ).fetchone()
    conn.close()
    return result[0] if result else None
```

---

## 数据导入建议

企业现有数据可能以Excel/纸质手册存在。后续可做：
- Excel批量导入功能（解析品牌+型号+规格→传感器映射）
- 手动录入界面（方便维护人员添加新零件）

**V1不做这些，先用SQLite命令行或DB Browser for SQLite手动建库。**

---

## Schema版本管理

同 `docs/SCHEMA.md` — schema变更需向后兼容且更新本文档。
