"""画流程图的规范与示例。外部 Agent 不需要另写提示词。"""

from __future__ import annotations

from typing import Any

from core.schema import SCHEMA_VERSION


def flow_spec() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "hard_rules": [
            "先听完口述。用户没有明确说「开始画」之前，不许改画布。",
            "用户确认后，先自动备份当前工程，再把图画到当前画布上。",
            "口述里能确定的部分先全部画出来。缺的信息按同类打包问，不要缺一个字段问一轮。",
            "用户答完后增量补到当前画布，直到体检通过。然后可以衔接现有五步要料。",
            "不要编造元器件型号。编码只从器件库查。",
            "canvas 坐标由程序按拓扑自动排，Agent 不要手填坐标。",
        ],
        "node_types": {
            "step": "普通步骤。成功出线最多一条，写在 flow.on_success_next_step。",
            "branch": "并行分支。outcomes[] 里每一条同时开始，action_type 为 parallel。",
            "merge": "汇合。flow.join_mode 固定 and，全部入线完成才继续。",
            "decision": "判断。成功一条、失败一条。",
            "end": "结束。",
        },
        "functions": {
            "actuator_output": "执行动作，占 DO。",
            "status_feedback": "状态反馈，占 DI。",
            "safety_input": "安全保护，占 DI。",
            "operator_action": "人工操作，走通讯，不占物理 IO。",
            "alarm_output": "报警指示，占 DO。",
            "alarm_notice": "报警提示，不占物理 IO。",
            "other": "其他。",
        },
        "executor_notes": {
            "cylinder": "要写 control_mode：单电控或双电控。缺了就打包问。",
            "vacuum": "破真空分三种：不破、吸盘自带 vacuum_break、单独破真空阀 break_only。",
            "servo": "可写 spec.has_brake。带刹车不加 DI/DO。回原顺序没说就打包问。",
            "heater": "加热要问温控表还是 PLC，以及功率/电压。温度检测可记 heater_unit_count 和 unit_power_w。",
        },
        "connections": {
            "success": "flow.on_success_next_step，outcomes.action_type=on_success",
            "fail": "flow.on_fail_next_step，outcomes.action_type=on_fail",
            "parallel": "只出现在 branch 的 outcomes[]",
        },
        "example": {
            "project": {"name": "取袋示例", "equipment_name": "取袋机", "plc_family": ""},
            "nodes": [
                {
                    "node_id": 1,
                    "name": "按下启动",
                    "type": "step",
                    "function": "operator_action",
                    "flow": {"on_success_next_step": 2},
                },
                {
                    "node_id": 2,
                    "name": "取袋气缸下降",
                    "type": "step",
                    "function": "actuator_output",
                    "executors": [{"type": "cylinder", "device_name": "取袋气缸", "control_mode": ""}],
                    "detections": [],
                    "flow": {"on_success_next_step": 3},
                },
                {
                    "node_id": 3,
                    "name": "结束",
                    "type": "end",
                    "flow": {},
                },
            ],
        },
        "tools": {
            "get_flow_spec": "先读这份规范。",
            "write_flowchart": "用户确认开始画之后，整张写入当前画布。必须 confirmed=true。",
            "patch_flowchart": "用户确认后增量改节点、连线和项目信息。必须 confirmed=true。",
            "check_flowchart": "随时体检，返回结构问题和按类别归纳的待补清单。",
        },
        "after_draw": "体检通过后，可以调用 attach 进入现有五步要料。",
    }
