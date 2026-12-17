编辑器写出的工程 JSON 以 Schema v1.18 为准，下游都读这一份.

卡片和属性标题显示 #node_id。伺服 spec.has_brake 默认不写，不加 DI/DO。温度检测可写 heater_unit_count 和 unit_power_w，没写按 1 和 600，不按套数加 DI。真空 spec.break_only 表示单独的破真空阀，1 个 DO；只有 vacuum_break 的旧吸盘仍是 2 个 DO。要料规则写在 SCHEMA §6.2，不改变点数。2026-12-17 补上的四条选型与要料硬规则（两线磁性开关、吸盘负压不进电气清单、默认触摸屏、模组必配模组线）也在 §6.2，不升 Schema 版本。JSON 是程序和以后各个 Agent 之间的契约，加字段要说明影响范围。