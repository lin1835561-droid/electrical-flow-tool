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


def plain_brief(session: dict[str, Any]) -> list[str]:
    task = session.get("task") if isinstance(session.get("task"), dict) else {}
    info = stage_info(int(session.get("stage") or task.get("stage") or 0))
    lines = []
    if not session.get("session_id"):
        return ["还没开始。你也可以直接让电脑上的 Agent 来做，它会从当前这一步接着干。"]
    name = info.get("name") or task.get("stage_name") or "要料"
    stage_id = info.get("id") or task.get("stage")
    if info.get("key") == "done" or session.get("status") == "done":
        lines.append("要料已经做完。")
    else:
        lines.append(f"现在是第 {stage_id} 步：{name}。")
    rules = task.get("rules") or info.get("rules") or []
    if rules and session.get("status") != "done":
        lines.append("这一步：" + str(rules[0]))
    flow = task.get("flow") if isinstance(task.get("flow"), dict) else {}
    if flow.get("node_count"):
        lines.append(f"当前流程图有 {flow.get('node_count')} 个步骤。")
    lib_dir = task.get("lib_dir") or session.get("lib_dir")
    if lib_dir:
        lines.append(f"器件库在 {lib_dir}。")
    handoff = task.get("handoff") if isinstance(task.get("handoff"), dict) else {}
    confirmed = handoff.get("confirmed") or []
    unresolved = handoff.get("unresolved") or []
    if confirmed:
        lines.append(f"上一环节已经定下来 {len(confirmed)} 条。")
    elif stage_id and int(stage_id) > 1:
        lines.append("上一环节还没有已经定下来的结果。")
    if unresolved:
        first = unresolved[0]
        question = ""
        if isinstance(first, dict):
            question = str(first.get("question") or first.get("reason") or "")
        extra = f"，例如：{question}" if question else ""
        lines.append(f"还有 {len(unresolved)} 个问题没解决{extra}。")
    paths = session.get("result_paths") if isinstance(session.get("result_paths"), dict) else {}
    if paths.get("csv"):
        lines.append(f"清单已经导出，文件在 {paths.get('csv')}。")
    elif paths.get("draft"):
        lines.append("底稿已经算出来，还没导出最终清单。")
    launch = session.get("launch") if isinstance(session.get("launch"), dict) else {}
    if launch.get("agent_id"):
        label = launch.get("label") or launch.get("agent_id")
        if launch.get("task_handed"):
            lines.append(f"当前这一步已经交给 {label}。")
        else:
            reason = str(launch.get("reason") or f"还没有把任务交给 {label}。")
            lines.append(reason if reason.endswith("。") else reason + "。")
        for item in launch.get("remaining_setup") or []:
            text = str(item).strip()
            if text and text not in lines and text not in (launch.get("reason") or ""):
                lines.append(text if text.endswith("。") else text + "。")
    if session.get("waiting_for_reply"):
        questions = session.get("open_questions") or []
        last = questions[-1] if questions else {}
        ask = last.get("text") if isinstance(last, dict) else ""
        lines.append("正在等你回复" + (f"：{ask}" if ask else "") + "。")
    replies = session.get("user_replies") or []
    if replies:
        last_reply = replies[-1]
        text = last_reply.get("text") if isinstance(last_reply, dict) else str(last_reply)
        if text:
            lines.append(f"你已回复：{text}")
    return lines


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
