"""要料五步闭环的环节定义、规则和交接压缩。"""

from __future__ import annotations

from typing import Any

STAGES = (
    {
        "id": 1,
        "key": "review_flow",
        "name": "初看流程图",
        "actor": "agent",
        "rules": [
            "只看当前流程图，抓明显画岔、漏勾和缺项。",
            "不要编造元器件型号或物料编码。",
            "不要改 data/nodes.json，也不要改流程图文件。",
            "把发现写成 findings；拿不准的写成 questions。",
            "本环节结束后由程序进入脚本打底，不要自己算清单。",
        ],
    },
    {
        "id": 2,
        "key": "script_draft",
        "name": "脚本打底",
        "actor": "script",
        "rules": [
            "由程序按当前器件库和规则包打底。",
            "未知元件、缺参数、疑似画岔写入待判断项，不中断。",
        ],
    },
    {
        "id": 3,
        "key": "resolve_pending",
        "name": "补齐判断",
        "actor": "agent",
        "rules": [
            "只处理上一环节交出的待判断项和已确认决定。",
            "物料编码只能从当前器件库选，禁止编造。",
            "能判断的写入 resolutions；拿不准的集中提问，等人回复后再交。",
            "不要重做初看流程图，也不要自己做硬校验导出。",
        ],
    },
    {
        "id": 4,
        "key": "script_check",
        "name": "硬校验并导出",
        "actor": "script",
        "rules": [
            "由程序核对编码、数量、必配和机械供货项，并导出 CSV。",
        ],
    },
    {
        "id": 5,
        "key": "final_review",
        "name": "终审和系统自检",
        "actor": "agent",
        "rules": [
            "用工程常识复核整机清单、点数和待判断是否已闭环。",
            "检查系统本身：流程图缺字段、规则漏洞、库与手册矛盾。",
            "写出 review 和 system_suggestions。",
            "不要擅自改规则包或流程图；改系统要等工程师点头。",
        ],
    },
)

STAGE_BY_ID = {item["id"]: item for item in STAGES}
HANDOFF_LIMIT = 40
LINE_LIMIT = 80


def stage_info(stage_id: int) -> dict[str, Any]:
    item = STAGE_BY_ID.get(stage_id)
    if not item:
        return {"id": stage_id, "key": "done", "name": "已完成", "actor": "none", "rules": []}
    return dict(item)


def next_stage_id(stage_id: int) -> int:
    return stage_id + 1 if stage_id < 5 else 6


def compact_flow(flow: Any) -> dict[str, Any]:
    if isinstance(flow, list):
        nodes = flow
        project = {}
        devices = []
    elif isinstance(flow, dict):
        nodes = flow.get("nodes") if isinstance(flow.get("nodes"), list) else []
        project = flow.get("project") if isinstance(flow.get("project"), dict) else {}
        devices = flow.get("devices") if isinstance(flow.get("devices"), list) else []
    else:
        nodes, project, devices = [], {}, []
    slim_nodes = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        slim_nodes.append({
            "node_id": node.get("node_id"),
            "name": node.get("name"),
            "type": node.get("type"),
            "function": node.get("function"),
            "executors": node.get("executors") or [],
            "detections": node.get("detections") or [],
            "flow": {
                key: (node.get("flow") or {}).get(key)
                for key in (
                    "related_action_id",
                    "action_direction",
                    "same_position",
                    "on_success_next_step",
                    "on_fail_action",
                )
            },
        })
    return {
        "project": {
            "name": project.get("name"),
            "equipment_name": project.get("equipment_name"),
            "plc_brand": project.get("plc_brand") or project.get("plc_family"),
        },
        "devices": devices,
        "nodes": slim_nodes,
        "node_count": len(slim_nodes),
    }


def compact_lines(lines: Any) -> list[dict[str, Any]]:
    rows = []
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        rows.append({
            "code": line.get("code"),
            "name": line.get("name"),
            "model": line.get("model"),
            "qty": line.get("qty"),
            "status": line.get("status"),
            "estimate_mark": line.get("estimate_mark") or "",
        })
        if len(rows) >= LINE_LIMIT:
            break
    return rows


def compact_pending(items: Any) -> list[dict[str, Any]]:
    rows = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        rows.append({
            "id": item.get("id"),
            "kind": item.get("kind"),
            "node_id": item.get("node_id"),
            "reason": item.get("reason"),
            "question": item.get("question"),
        })
        if len(rows) >= HANDOFF_LIMIT:
            break
    return rows


def compact_questions(items: Any) -> list[dict[str, Any]]:
    rows = []
    for item in items or []:
        if isinstance(item, str) and item.strip():
            rows.append({"text": item.strip()})
        elif isinstance(item, dict) and (item.get("text") or item.get("question")):
            rows.append({
                "id": item.get("id"),
                "text": item.get("text") or item.get("question"),
            })
        if len(rows) >= HANDOFF_LIMIT:
            break
    return rows


def build_handoff(session: dict[str, Any]) -> dict[str, Any]:
    outputs = session.get("outputs") if isinstance(session.get("outputs"), dict) else {}
    draft = outputs.get("draft") if isinstance(outputs.get("draft"), dict) else {}
    check = outputs.get("check") if isinstance(outputs.get("check"), dict) else {}
    review = outputs.get("review") if isinstance(outputs.get("review"), dict) else {}
    findings = outputs.get("findings") if isinstance(outputs.get("findings"), list) else []
    confirmed = []
    for item in session.get("resolutions") or []:
        if isinstance(item, dict):
            confirmed.append(item)
        if len(confirmed) >= HANDOFF_LIMIT:
            break
    unresolved = compact_pending(draft.get("pending_decisions"))
    for question in compact_questions(session.get("open_questions")):
        unresolved.append({"kind": "question", "question": question.get("text"), "id": question.get("id")})
        if len(unresolved) >= HANDOFF_LIMIT:
            break
    return {
        "from_stage": session.get("stage"),
        "confirmed": confirmed,
        "findings": findings[:HANDOFF_LIMIT],
        "io": draft.get("io") or outputs.get("io"),
        "plc_brand": draft.get("plc_brand"),
        "lines": compact_lines(draft.get("lines")),
        "excluded": [
            {"name": item.get("name"), "reason": item.get("reason")}
            for item in (draft.get("excluded") or [])[:HANDOFF_LIMIT]
            if isinstance(item, dict)
        ],
        "check_ok": check.get("ok"),
        "result_paths": session.get("result_paths") or {},
        "unresolved": unresolved[:HANDOFF_LIMIT],
        "review": {
            "summary": review.get("summary"),
            "system_suggestions": (review.get("system_suggestions") or [])[:HANDOFF_LIMIT],
        } if review else {},
    }
