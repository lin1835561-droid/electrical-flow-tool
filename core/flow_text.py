"""把口述动作收成可画的节点。能确定的先画，缺的留给体检。"""

from __future__ import annotations

import json
import re
from typing import Any


_SPLIT = re.compile(r"[。；;，,\n]+|(?:然后|接着|之后|下一步|最后|再(?!次))")
_PARALLEL = re.compile(r"同时|并行|一起")
_END = re.compile(r"结束|完成全部|流程结束")
_START = re.compile(r"启动|开机|按下")
_DECISION = re.compile(r"如果|判断|是否")
_ALARM = re.compile(r"报警")

_EXEC_HINTS = (
    ("气缸", "cylinder"),
    ("吸盘", "vacuum"),
    ("真空", "vacuum"),
    ("伺服", "servo"),
    ("加热", "heater"),
    ("步进", "stepper"),
    ("电机", "motor"),
    ("阀", "valve"),
    ("推杆", "electric_actuator"),
)


def _guess_executor(name: str) -> dict[str, Any] | None:
    for hint, etype in _EXEC_HINTS:
        if hint in name:
            item: dict[str, Any] = {"type": etype, "device_name": name, "model": "", "control_mode": ""}
            if etype == "heater":
                item["spec"] = {}
            if etype == "servo":
                item["spec"] = {}
            if etype == "vacuum":
                item["spec"] = {}
            return item
    return None


def _function_for(name: str, executor: dict[str, Any] | None) -> str:
    if _ALARM.search(name):
        return "alarm_notice"
    if _START.search(name) and executor is None:
        return "operator_action"
    if executor:
        return "actuator_output"
    if any(word in name for word in ("检测", "到位", "有袋", "温度")):
        return "status_feedback"
    return "other"


def parse_oral_flow(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if not raw:
        raise ValueError("还没有听到设备动作。")
    if raw.startswith("{") or raw.startswith("["):
        data = json.loads(raw)
        if isinstance(data, list):
            return {"nodes": data, "project": {}}
        if isinstance(data, dict) and isinstance(data.get("nodes"), list):
            return data
        raise ValueError("这段文字不是能画的流程图。")

    clauses = [part.strip(" ，,") for part in _SPLIT.split(raw) if part and part.strip(" ，,")]
    clauses = [re.sub(r"^(然后|接着|之后|下一步|最后)", "", part).strip(" ，,") for part in clauses]
    clauses = [part for part in clauses if part]
    if not clauses:
        raise ValueError("还没有听到设备动作。")

    nodes: list[dict[str, Any]] = []
    next_id = 1

    def add_node(name: str, node_type: str = "step") -> dict[str, Any]:
        nonlocal next_id
        executor = None if node_type != "step" else _guess_executor(name)
        node = {
            "node_id": next_id,
            "name": name,
            "type": node_type,
            "function": "other" if node_type != "step" else _function_for(name, executor),
            "executors": [executor] if executor else [],
            "detections": [],
            "flow": {},
            "outcomes": [],
        }
        next_id += 1
        nodes.append(node)
        return node

    prev: dict[str, Any] | None = None
    for clause in clauses:
        if _PARALLEL.search(clause) and ("和" in clause or "、" in clause or "," in clause):
            parts = [p.strip() for p in re.split(r"和|、|,|，", _PARALLEL.sub("", clause)) if p.strip()]
            if len(parts) >= 2:
                branch = add_node("同时开始", "branch")
                if prev:
                    prev.setdefault("flow", {})["on_success_next_step"] = branch["node_id"]
                    prev["outcomes"] = [{"condition": "", "target_node": branch["node_id"], "action_type": "on_success"}]
                children = [add_node(part) for part in parts]
                branch["outcomes"] = [
                    {"condition": "", "target_node": child["node_id"], "action_type": "parallel"}
                    for child in children
                ]
                merge = add_node("等齐", "merge")
                merge["flow"] = {"join_mode": "and"}
                for child in children:
                    child["flow"] = {"on_success_next_step": merge["node_id"]}
                    child["outcomes"] = [{"condition": "", "target_node": merge["node_id"], "action_type": "on_success"}]
                prev = merge
                continue
        node_type = "end" if _END.fullmatch(clause) or clause in ("结束", "完成") else ("decision" if _DECISION.search(clause) else "step")
        node = add_node(clause, node_type)
        if prev and prev.get("type") != "end":
            if prev.get("type") == "branch":
                pass
            else:
                prev.setdefault("flow", {})["on_success_next_step"] = node["node_id"]
                prev["outcomes"] = [{"condition": "", "target_node": node["node_id"], "action_type": "on_success"}]
        prev = node

    if nodes and nodes[-1].get("type") != "end":
        end = add_node("结束", "end")
        last = nodes[-2]
        if last.get("type") != "branch":
            last.setdefault("flow", {})["on_success_next_step"] = end["node_id"]
            last["outcomes"] = [{"condition": "", "target_node": end["node_id"], "action_type": "on_success"}]

    related_roots: dict[str, int] = {}
    for node in nodes:
        execs = node.get("executors") or []
        if not execs:
            continue
        key = str(execs[0].get("type") or "") + ":" + str(execs[0].get("device_name") or "")
        if key in related_roots:
            node.setdefault("flow", {})["related_action_id"] = related_roots[key]
        else:
            related_roots[key] = node["node_id"]

    return {"project": {}, "nodes": nodes}
