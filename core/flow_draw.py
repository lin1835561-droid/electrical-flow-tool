"""把流程图写入当前画布：先备份，再规整、排版、体检。"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Optional

import config
from core.data_store import assemble_project, load_project_file, save_devices, save_project_file
from core.flow_health import check_flow, plain_pending
from core.flow_layout import layout_nodes
from core.flow_spec import flow_spec
from core.flow_text import parse_oral_flow
from core.node_api import build_imported_node, load_nodes, save_nodes
from core.schema import SCHEMA_VERSION
from core.transfer_api import list_backups, restore_backup, snapshot_current

REV_NAME = "canvas_rev.json"


def _rev_path() -> str:
    return os.path.join(config.DATA_DIR, REV_NAME)


def canvas_revision() -> dict[str, Any]:
    path = _rev_path()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("rev"), int):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    stamp = 0
    nodes_path = os.path.join(config.DATA_DIR, "nodes.json")
    if os.path.exists(nodes_path):
        stamp = int(os.path.getmtime(nodes_path))
    return {"rev": stamp, "updated_at": "", "writer": "editor"}


def bump_canvas_revision(writer: str = "flow") -> dict[str, Any]:
    current = canvas_revision()
    rev = int(current.get("rev") or 0) + 1
    payload = {
        "rev": rev,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "writer": writer,
    }
    os.makedirs(config.DATA_DIR, exist_ok=True)
    with open(_rev_path(), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    return payload


def require_confirmed(args: dict[str, Any]) -> None:
    if args.get("confirmed") is True:
        return
    raise ValueError("用户还没有确认开始画，不能改画布。")


def _project_fields(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    fields = dict(raw)
    if "plc_brand" in fields and "plc_family" not in fields:
        fields["plc_family"] = fields.pop("plc_brand")
    else:
        fields.pop("plc_brand", None)
    return fields


def _sync_outcomes(node: dict[str, Any]) -> dict[str, Any]:
    flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
    outcomes = node.get("outcomes") if isinstance(node.get("outcomes"), list) else []
    outcomes = [item for item in outcomes if isinstance(item, dict)]
    if node.get("type") == "branch":
        node["flow"] = flow
        node["outcomes"] = outcomes
        return node
    have = {(item.get("action_type") or "on_success", item.get("target_node")) for item in outcomes}
    success = flow.get("on_success_next_step")
    fail = flow.get("on_fail_next_step")
    if isinstance(success, int) and ("on_success", success) not in have:
        outcomes.append({"condition": "", "target_node": success, "action_type": "on_success"})
    if isinstance(fail, int) and ("on_fail", fail) not in have:
        outcomes.append({"condition": "", "target_node": fail, "action_type": "on_fail"})
    if not isinstance(success, int):
        for item in outcomes:
            if (item.get("action_type") or "on_success") == "on_success" and isinstance(item.get("target_node"), int):
                flow["on_success_next_step"] = item["target_node"]
                break
    if not isinstance(fail, int):
        for item in outcomes:
            if item.get("action_type") == "on_fail" and isinstance(item.get("target_node"), int):
                flow["on_fail_next_step"] = item["target_node"]
                break
    node["flow"] = flow
    node["outcomes"] = outcomes
    return node


def _collect_nodes(raw_nodes: list[Any]) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    next_id = 1
    for item in raw_nodes:
        if not isinstance(item, dict):
            continue
        node = build_imported_node(item, next_id)
        next_id = max(next_id, int(node.get("node_id") or 0)) + 1
        collected.append(_sync_outcomes(node))
    seen: set[int] = set()
    for node in collected:
        node_id = int(node.get("node_id") or 0)
        if node_id in seen:
            node_id = next_id
            node["node_id"] = node_id
            next_id += 1
        seen.add(node_id)
    return collected


def _apply_project(fields: dict[str, Any]) -> None:
    if not fields:
        return
    data = load_project_file()
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    project.update(fields)
    data["project"] = project
    data["schema_version"] = SCHEMA_VERSION
    save_project_file(data)


def _plain_result(backup: str, nodes: list[dict[str, Any]], health: dict[str, Any]) -> dict[str, Any]:
    pending_lines = plain_pending(health.get("pending") or [])
    brief = [
        "画了 " + str(len(nodes)) + " 步。",
        ("原工程备份在 " + backup + "。") if backup else "这次没有写出备份。",
    ]
    if pending_lines:
        brief.append("还缺这些信息：" + " ".join(pending_lines))
    elif health.get("stats", {}).get("error_count"):
        brief.append("图上还有 " + str(health["stats"]["error_count"]) + " 处结构问题。")
    else:
        brief.append("体检通过，可以开始要料。")
    return {
        "backup": backup,
        "node_count": len(nodes),
        "health": health,
        "pending": health.get("pending") or [],
        "brief": brief,
        "revision": canvas_revision(),
    }


def write_flowchart(args: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    payload = args or {}
    require_confirmed(payload)
    raw_nodes = payload.get("nodes")
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise ValueError("没有可画的节点。")
    backup = snapshot_current()
    nodes = _collect_nodes(raw_nodes)
    layout_nodes(nodes, keep_existing=False)
    save_nodes(nodes)
    _apply_project(_project_fields(payload.get("project")))
    if isinstance(payload.get("devices"), list):
        save_devices([d for d in payload["devices"] if isinstance(d, dict)])
    bump_canvas_revision("flow")
    view = assemble_project()
    health = check_flow(view.get("nodes"), view.get("project") if isinstance(view.get("project"), dict) else {})
    result = _plain_result(backup, nodes, health)
    result["project"] = view
    return result


def _index_nodes(nodes: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    return {int(n["node_id"]): n for n in nodes if isinstance(n.get("node_id"), int)}


def _connect(node: dict[str, Any], target: int, action: str) -> None:
    flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
    outcomes = node.get("outcomes") if isinstance(node.get("outcomes"), list) else []
    if node.get("type") == "branch" or action == "parallel":
        node["type"] = "branch" if node.get("type") == "branch" else node.get("type")
        action = "parallel" if node.get("type") == "branch" else action
    exists = any(
        isinstance(item, dict) and item.get("target_node") == target and (item.get("action_type") or "on_success") == action
        for item in outcomes
    )
    if not exists:
        outcomes.append({"condition": "", "target_node": target, "action_type": action})
    if action == "on_success" and node.get("type") != "branch":
        flow["on_success_next_step"] = target
    if action == "on_fail":
        flow["on_fail_next_step"] = target
    node["flow"] = flow
    node["outcomes"] = outcomes
    _sync_outcomes(node)


def _disconnect(node: dict[str, Any], target: Optional[int], action: Optional[str]) -> None:
    flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
    outcomes = []
    for item in node.get("outcomes") or []:
        if not isinstance(item, dict):
            continue
        same_target = target is None or item.get("target_node") == target
        same_action = not action or (item.get("action_type") or "on_success") == action
        if same_target and same_action:
            continue
        outcomes.append(item)
    if target is None or flow.get("on_success_next_step") == target:
        if not action or action == "on_success":
            flow["on_success_next_step"] = None
    if target is None or flow.get("on_fail_next_step") == target:
        if not action or action == "on_fail":
            flow["on_fail_next_step"] = None
    node["flow"] = flow
    node["outcomes"] = outcomes


def patch_flowchart(args: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    payload = args or {}
    require_confirmed(payload)
    backup = snapshot_current()
    nodes = load_nodes()
    by_id = _index_nodes(nodes)

    for nid in payload.get("delete_nodes") or []:
        if isinstance(nid, int) and nid in by_id:
            nodes = [n for n in nodes if n.get("node_id") != nid]
            by_id.pop(nid, None)
            for node in nodes:
                _disconnect(node, nid, None)

    next_id = (max(by_id) + 1) if by_id else 1
    for raw in payload.get("add_nodes") or []:
        if not isinstance(raw, dict):
            continue
        node = build_imported_node(raw, next_id)
        if node["node_id"] in by_id:
            node["node_id"] = next_id
        next_id = max(next_id, int(node["node_id"])) + 1
        node = _sync_outcomes(node)
        nodes.append(node)
        by_id[int(node["node_id"])] = node

    for raw in payload.get("update_nodes") or []:
        if not isinstance(raw, dict) or not isinstance(raw.get("node_id"), int):
            continue
        current = by_id.get(raw["node_id"])
        if current is None:
            continue
        merged = dict(current)
        for key, value in raw.items():
            if key in ("node_id", "id"):
                continue
            if key in ("flow", "canvas") and isinstance(value, dict) and isinstance(merged.get(key), dict):
                nested = dict(merged[key])
                nested.update(value)
                merged[key] = nested
            else:
                merged[key] = value
        updated = _sync_outcomes(build_imported_node(merged, raw["node_id"]))
        updated["node_id"] = raw["node_id"]
        for idx, node in enumerate(nodes):
            if node.get("node_id") == raw["node_id"]:
                nodes[idx] = updated
                by_id[raw["node_id"]] = updated
                break

    for link in payload.get("connections") or []:
        if not isinstance(link, dict):
            continue
        src = by_id.get(link.get("from") or link.get("source"))
        tgt = link.get("to") or link.get("target")
        if src is None or not isinstance(tgt, int):
            continue
        _connect(src, tgt, str(link.get("action_type") or "on_success"))

    for link in payload.get("remove_connections") or []:
        if not isinstance(link, dict):
            continue
        src = by_id.get(link.get("from") or link.get("source"))
        if src is None:
            continue
        tgt = link.get("to") or link.get("target")
        _disconnect(src, tgt if isinstance(tgt, int) else None, link.get("action_type"))

    layout_nodes(nodes, keep_existing=not payload.get("relayout"))
    save_nodes(nodes)
    _apply_project(_project_fields(payload.get("project")))
    bump_canvas_revision("flow")
    view = assemble_project()
    health = check_flow(view.get("nodes"), view.get("project") if isinstance(view.get("project"), dict) else {})
    result = _plain_result(backup, nodes, health)
    result["project"] = view
    return result


def check_flowchart() -> dict[str, Any]:
    view = assemble_project()
    health = check_flow(view.get("nodes"), view.get("project") if isinstance(view.get("project"), dict) else {})
    health["brief"] = plain_pending(health.get("pending") or []) or (
        ["体检通过，可以开始要料。"] if health.get("ok") else ["图上还有结构问题，先补连线。"]
    )
    health["revision"] = canvas_revision()
    return health


def draw_from_text(args: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    payload = args or {}
    require_confirmed(payload)
    parsed = parse_oral_flow(str(payload.get("text") or ""))
    if payload.get("project"):
        parsed["project"] = payload.get("project")
    parsed["confirmed"] = True
    return write_flowchart(parsed)


def restore_last_backup(name: str = "") -> dict[str, Any]:
    result = restore_backup(name)
    bump_canvas_revision("flow")
    result["revision"] = canvas_revision()
    result["backups"] = list_backups()
    return result


def get_flow_spec() -> dict[str, Any]:
    return flow_spec()
