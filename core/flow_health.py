"""流程图体检：结构问题 + 按类别归纳的待补信息。"""

from __future__ import annotations

from typing import Any, Optional

from core.data_store import assemble_project
from core.flow_layout import out_edges
from core.node_api import load_nodes

STRUCT_TYPES = {"merge", "branch", "end"}


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _label(node: dict[str, Any]) -> str:
    return "#" + str(node.get("node_id")) + " " + (_text(node.get("name")) or "（未命名）")


def _executors(node: dict[str, Any]) -> list[dict[str, Any]]:
    items = node.get("executors")
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _detections(node: dict[str, Any]) -> list[dict[str, Any]]:
    items = node.get("detections")
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _flow(node: dict[str, Any]) -> dict[str, Any]:
    flow = node.get("flow")
    return flow if isinstance(flow, dict) else {}


def check_flow(nodes: Optional[list[dict[str, Any]]] = None, project: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    if nodes is None or project is None:
        view = assemble_project()
        if nodes is None:
            nodes = view.get("nodes") if isinstance(view.get("nodes"), list) else load_nodes()
        if project is None:
            project = view.get("project") if isinstance(view.get("project"), dict) else {}
    nodes = [n for n in (nodes or []) if isinstance(n, dict)]
    project = project if isinstance(project, dict) else {}
    by_id = {n.get("node_id"): n for n in nodes if isinstance(n.get("node_id"), int)}

    issues: list[dict[str, Any]] = []
    edges: list[tuple[int, int, str]] = []
    dangling: list[tuple[int, int, str]] = []
    for node in nodes:
        src = node.get("node_id")
        if not isinstance(src, int):
            continue
        for action, tgt in out_edges(node):
            if tgt in by_id:
                edges.append((src, tgt, action))
            else:
                dangling.append((src, tgt, action))

    indeg = {nid: 0 for nid in by_id}
    outdeg = {nid: 0 for nid in by_id}
    adj: dict[int, list[int]] = {nid: [] for nid in by_id}
    incoming: dict[int, list[int]] = {nid: [] for nid in by_id}
    for src, tgt, _action in edges:
        outdeg[src] += 1
        indeg[tgt] += 1
        adj[src].append(tgt)
        incoming[tgt].append(src)

    isolated: set[int] = set()
    has_dangling = {src for src, _tgt, _a in dangling}

    for src, tgt, action in dangling:
        src_node = by_id[src]
        issues.append({
            "rule": "dangling",
            "severity": "error",
            "node_id": src,
            "message": _label(src_node) + " 有一条出线指向的块已经不存在了",
            "detail": "目标 #" + str(tgt) + " 找不到（" + action + "）。",
        })

    for nid, node in by_id.items():
        if indeg[nid] == 0 and outdeg[nid] == 0:
            isolated.add(nid)
            issues.append({
                "rule": "isolated",
                "severity": "error",
                "node_id": nid,
                "message": _label(node) + " 跟流程完全断开",
                "detail": "没有来源，也没有去向。",
            })

    for nid, node in by_id.items():
        if outdeg[nid] > 0 or nid in isolated or nid in has_dangling:
            continue
        if node.get("type") == "end" or node.get("function") == "alarm_notice":
            continue
        issues.append({
            "rule": "deadend",
            "severity": "error",
            "node_id": nid,
            "message": _label(node) + " 没有下一步",
            "detail": "既不是结束，也不是报警提示。",
        })

    starts = [nid for nid in by_id if indeg[nid] == 0]
    if nodes and not starts:
        issues.append({
            "rule": "no-start",
            "severity": "error",
            "node_id": None,
            "message": "整张图找不到起点",
            "detail": "每个块都有入线，可能连成了闭环。",
        })
    elif starts:
        visited = set(starts)
        queue = list(starts)
        while queue:
            cur = queue.pop(0)
            for tgt in adj[cur]:
                if tgt not in visited:
                    visited.add(tgt)
                    queue.append(tgt)
        for nid, node in by_id.items():
            if nid not in visited:
                issues.append({
                    "rule": "unreachable",
                    "severity": "error",
                    "node_id": nid,
                    "message": _label(node) + " 从起点走不到",
                    "detail": "从起始块顺着线走不到它。",
                })

    for nid, node in by_id.items():
        if node.get("type") != "merge":
            continue
        if len(set(incoming[nid])) < 2:
            issues.append({
                "rule": "merge-wait",
                "severity": "error",
                "node_id": nid,
                "message": _label(node) + " 汇合后还在等，但进来的路不够",
                "detail": "汇合要等全部入线都完成。现在进来的路少于两条，会一直等下去。",
            })

    pending_groups: dict[str, list[str]] = {}

    def add_pending(category: str, text: str) -> None:
        pending_groups.setdefault(category, [])
        if text not in pending_groups[category]:
            pending_groups[category].append(text)

    family = _text(project.get("plc_family") or project.get("plc_brand"))
    if not family:
        add_pending("项目信息", "PLC 用哪个品牌？")
    if not _text(project.get("equipment_name")) and not _text(project.get("name")):
        add_pending("项目信息", "这台设备叫什么名字？")

    home_needed = False
    for node in nodes:
        if node.get("type") in STRUCT_TYPES:
            continue
        related = _flow(node).get("related_action_id")
        direction = _flow(node).get("action_direction")
        for exe in _executors(node):
            etype = _text(exe.get("type"))
            spec = exe.get("spec") if isinstance(exe.get("spec"), dict) else {}
            name = _text(exe.get("device_name")) or _label(node)
            if etype in ("cylinder", "valve") and not related:
                mode = _text(exe.get("control_mode"))
                if mode not in ("单电控", "双电控"):
                    add_pending("气缸控制方式", name + " 是单电控还是双电控？")
            if etype == "heater":
                if not _text(spec.get("temp_control")):
                    add_pending("加热参数", name + " 用温控表还是 PLC 控温？")
                if not _text(spec.get("power")) and not _text(spec.get("voltage")):
                    add_pending("加热参数", name + " 的功率或电压是多少？")
            if etype == "vacuum" and not spec.get("vacuum_break") and not spec.get("break_only"):
                add_pending("破真空", name + " 要不要破真空？是吸盘自带，还是单独一只破真空阀？")
            if etype == "servo":
                if "has_brake" not in spec:
                    add_pending("伺服刹车", name + " 带不带刹车？")
                home_needed = True
            if etype in ("stepper", "electric_actuator"):
                home_needed = True
        if related and not direction:
            add_pending("关联动作", _label(node) + " 关联了前面的动作，方向是同向、反向还是停止？")
        needs_detect = (
            node.get("function") in ("actuator_output", "status_feedback")
            and node.get("type") == "step"
            and not related
        )
        if needs_detect and not _detections(node) and node.get("function") != "operator_action":
            if any(_text(exe.get("type")) in ("cylinder", "servo", "vacuum", "heater") for exe in _executors(node)) or node.get("function") == "status_feedback":
                add_pending("检测开关", _label(node) + " 用什么检测来确认做完？")

    if home_needed:
        has_home = False
        for node in nodes:
            flow = _flow(node)
            if flow.get("action_direction") == "home":
                has_home = True
            for exe in _executors(node):
                spec = exe.get("spec") if isinstance(exe.get("spec"), dict) else {}
                cfg = exe.get("io_config") if isinstance(exe.get("io_config"), dict) else {}
                if spec.get("home") or cfg.get("di_home"):
                    has_home = True
        if not has_home:
            add_pending("回原顺序", "伺服或步进开机后按什么顺序回原点？")

    pending = []
    for category, items in pending_groups.items():
        pending.append({
            "category": category,
            "items": items,
            "question": category + "：" + "；".join(items),
        })

    error_count = sum(1 for item in issues if item["severity"] == "error")
    warn_count = sum(1 for item in issues if item["severity"] == "warn")
    return {
        "ok": error_count == 0 and not pending,
        "issues": issues,
        "pending": pending,
        "stats": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "error_count": error_count,
            "warn_count": warn_count,
            "pending_count": len(pending),
        },
    }


def plain_pending(pending: list[dict[str, Any]]) -> list[str]:
    lines = []
    for group in pending:
        items = group.get("items") or []
        if items:
            lines.append(str(group.get("category") or "待补") + "还没定：" + "；".join(str(x) for x in items))
    return lines
