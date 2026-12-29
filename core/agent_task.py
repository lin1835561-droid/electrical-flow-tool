"""当前环节任务包：交给 Agent 的资料，不含上一环节全文记录。"""

from __future__ import annotations

import json
from typing import Any

from core.agent_stages import compact_flow, stage_info


def build_task(session: dict[str, Any]) -> dict[str, Any]:
    info = stage_info(int(session.get("stage") or 0))
    handoff = session.get("handoff") if isinstance(session.get("handoff"), dict) else {}
    return {
        "session_id": session.get("session_id"),
        "conversation_id": session.get("conversation_id"),
        "stage": info.get("id"),
        "stage_name": info.get("name"),
        "stage_key": info.get("key"),
        "actor": info.get("actor"),
        "rules": list(info.get("rules") or []),
        "flow": compact_flow(session.get("flow")),
        "lib_dir": session.get("lib_dir") or "",
        "handoff": {
            "confirmed": handoff.get("confirmed") or [],
            "findings": handoff.get("findings") or [],
            "io": handoff.get("io"),
            "plc_brand": handoff.get("plc_brand"),
            "lines": handoff.get("lines") or [],
            "excluded": handoff.get("excluded") or [],
            "check_ok": handoff.get("check_ok"),
            "result_paths": handoff.get("result_paths") or session.get("result_paths") or {},
            "unresolved": handoff.get("unresolved") or [],
        },
        "open_questions": session.get("open_questions") or [],
        "user_replies": session.get("user_replies") or [],
        "result_paths": session.get("result_paths") or {},
        "waiting_for_reply": bool(session.get("waiting_for_reply")),
        "tools": [
            "attach",
            "get_current_stage",
            "get_stage_context",
            "search_parts",
            "ask_user",
            "submit_stage_output",
        ],
        "instruction": (
            f"当前是第 {info.get('id')} 步「{info.get('name')}」。"
            "只按本环节规则工作。先调用 attach 或 get_stage_context。"
            "编码只从器件库查。提问用 ask_user。完成后用 submit_stage_output 提交。"
            "不要让用户手写提示词或敲命令。"
        ),
    }


def task_prompt(task: dict[str, Any]) -> str:
    flow = task.get("flow") if isinstance(task.get("flow"), dict) else {}
    handoff = task.get("handoff") if isinstance(task.get("handoff"), dict) else {}
    rules = "\n".join(f"- {item}" for item in (task.get("rules") or []))
    return "\n".join([
        "你已接入电气流程工具，请立刻开始当前环节，不要等待用户再写提示词。",
        f"当前环节：第 {task.get('stage')} 步「{task.get('stage_name')}」",
        f"对话编号：{task.get('conversation_id')}",
        "本环节规则：",
        rules or "- （无）",
        f"器件库位置：{task.get('lib_dir')}",
        f"当前流程图节点数：{flow.get('node_count')}",
        "当前流程图：",
        json.dumps(flow, ensure_ascii=False),
        "上一环节交接的已确认结果和未解决问题：",
        json.dumps(handoff, ensure_ascii=False),
        "用户回复：",
        json.dumps(task.get("user_replies") or [], ensure_ascii=False),
        str(task.get("instruction") or ""),
        "可用工具：attach、get_current_stage、get_stage_context、search_parts、ask_user、submit_stage_output。",
    ])
