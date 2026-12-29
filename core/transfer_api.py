"""工程文件的导入 / 备份后端 API（phase3-update2-009）。

前端「另存为…」导出的 JSON，可以通过本模块的 POST /api/import 整体导入回编辑器。

文件分工（导入是"整体覆盖"，与逐条 CRUD 不同）：
    data/project.json  ← 项目元信息，经 core.data_store 读写
    data/devices.json  ← 器件库，经 core.data_store 读写
    data/nodes.json    ← 节点数组，经 core.node_api.save_nodes 读写
    data/backups/      ← 每次导入前，当前工程自动快照一份（防止误打开不可逆）

导入是破坏性操作，所以顺序固定为：**先快照、再覆盖**。
快照只保留最近 BACKUP_KEEP 份，避免目录无限增长。

节点 `canvas`（画布坐标）会随工程文件一起导入 / 导出，让布局也跟着工程走。
该字段是**编辑器专用**，不含电气语义，下游 Agent 应忽略（见 docs/SCHEMA.md §2）。
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from flask import Blueprint, jsonify, request

import config
from core.data_store import (
    assemble_project,
    load_project_file,
    save_devices,
    save_project_file,
)
from core.node_api import build_imported_node, save_nodes
from core.schema import SCHEMA_VERSION

transfer_bp = Blueprint("transfer_bp", __name__, url_prefix="/api")

BACKUP_DIR_NAME = "backups"
BACKUP_KEEP = 10  # 只保留最近 10 份快照


# ---------------------------------------------------------------- 备份

def _backup_dir() -> str:
    """快照目录：<config.DATA_DIR>/backups。"""
    return os.path.join(config.DATA_DIR, BACKUP_DIR_NAME)


def _safe_name(text: Any) -> str:
    """把项目名净化成安全的文件名片段（去掉路径分隔符与 Windows 非法字符）。"""
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(text or "")).strip("_")
    return cleaned or "untitled"


def _prune_backups() -> None:
    """按修改时间只保留最近的 BACKUP_KEEP 份快照。"""
    directory = _backup_dir()
    try:
        items = [
            os.path.join(directory, name)
            for name in os.listdir(directory)
            if name.lower().endswith(".json")
        ]
    except OSError:
        return
    items.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for stale in items[BACKUP_KEEP:]:
        try:
            os.remove(stale)
        except OSError:
            pass


def snapshot_current() -> str:
    """把当前工程整体快照到 data/backups/，返回文件名；失败返回空串（不阻断导入）。"""
    try:
        view = assemble_project()
        project = view.get("project") if isinstance(view.get("project"), dict) else {}
        stamp = time.strftime("%Y%m%d-%H%M%S")
        name = _safe_name(project.get("name")) + "_" + stamp + ".json"

        directory = _backup_dir()
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, name)
        if os.path.exists(path):
            name = _safe_name(project.get("name")) + "_" + stamp + "-" + str(int(time.time() * 1000) % 1000) + ".json"
            path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(view, fh, ensure_ascii=False, indent=2)

        _prune_backups()
        return name
    except Exception:
        return ""


def _snapshot_current() -> str:
    return snapshot_current()


def list_backups() -> list[dict[str, Any]]:
    directory = _backup_dir()
    items: list[dict[str, Any]] = []
    try:
        names = [name for name in os.listdir(directory) if name.lower().endswith(".json")]
    except OSError:
        return []
    names.sort(key=lambda name: os.path.getmtime(os.path.join(directory, name)), reverse=True)
    for name in names:
        path = os.path.join(directory, name)
        entry: dict[str, Any] = {"name": name, "mtime": int(os.path.getmtime(path))}
        try:
            with open(path, "r", encoding="utf-8") as fh:
                snap = json.load(fh)
            project = snap.get("project") if isinstance(snap, dict) and isinstance(snap.get("project"), dict) else {}
            nodes = snap.get("nodes") if isinstance(snap, dict) and isinstance(snap.get("nodes"), list) else []
            entry["project_name"] = project.get("name") or ""
            entry["node_count"] = len(nodes)
        except (OSError, json.JSONDecodeError, TypeError):
            entry["project_name"] = ""
            entry["node_count"] = 0
        items.append(entry)
    return items


def restore_backup(name: str = "") -> dict[str, Any]:
    """先备份当前工程，再用指定快照覆盖。name 为空则用最近一份。"""
    backups = list_backups()
    if not backups:
        raise ValueError("还没有自动备份可切回。")
    chosen = name.strip() if isinstance(name, str) else ""
    if not chosen:
        chosen = backups[0]["name"]
    if chosen != os.path.basename(chosen) or not chosen.lower().endswith(".json"):
        raise ValueError("备份名不合法。")
    path = os.path.join(_backup_dir(), chosen)
    if not os.path.isfile(path):
        raise ValueError("找不到这份备份。")
    with open(path, "r", encoding="utf-8") as fh:
        payload = json.load(fh)
    if not isinstance(payload, dict) or not isinstance(payload.get("nodes"), list):
        raise ValueError("备份文件结构不对。")

    backup_name = snapshot_current()
    imported_nodes = _collect_nodes(payload.get("nodes") or [])
    save_nodes(imported_nodes)
    raw_devices = payload.get("devices") if isinstance(payload.get("devices"), list) else []
    save_devices([d for d in raw_devices if isinstance(d, dict)])
    file_view = load_project_file()
    raw_project = payload.get("project") if isinstance(payload.get("project"), dict) else {}
    file_view["project"] = raw_project
    file_view["schema_version"] = SCHEMA_VERSION
    if isinstance(payload.get("manual_additions"), list):
        file_view["manual_additions"] = payload["manual_additions"]
    save_project_file(file_view)
    try:
        from core.flow_draw import bump_canvas_revision
        bump_canvas_revision("flow")
    except Exception:
        pass
    return {
        "ok": True,
        "restored": chosen,
        "backup": backup_name,
        "project": assemble_project(),
    }


# ---------------------------------------------------------------- 导入

def _collect_nodes(raw_nodes: list[Any]) -> list[dict[str, Any]]:
    """规整整份节点列表，并保证 node_id 唯一。"""
    collected: list[dict[str, Any]] = []
    next_id = 1
    for item in raw_nodes:
        if not isinstance(item, dict):
            continue
        node = build_imported_node(item, next_id)
        next_id = max(next_id, int(node.get("node_id") or 0)) + 1
        collected.append(node)

    seen: set[int] = set()
    for node in collected:
        node_id = int(node.get("node_id") or 0)
        if node_id in seen:  # 文件里 ID 重复 → 顺延一个未占用的
            node_id = next_id
            node["node_id"] = node_id
            next_id += 1
        seen.add(node_id)
    return collected


@transfer_bp.route("/import", methods=["POST"])
def import_project():
    """用一个完整工程文件整体覆盖当前工程。

    请求体 = 导出文件的内容：
        {"schema_version": "...", "project": {...}, "devices": [...], "nodes": [...]}
    成功 200 → {"ok": true, "backup": "<快照文件名>", "imported": {...}, "project": <组装视图>}
    失败 400 → {"error": "..."}
    """
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "请求体必须是 JSON 对象"}), 400

    raw_nodes = payload.get("nodes")
    if not isinstance(raw_nodes, list):
        return jsonify({"error": "工程文件缺少 nodes 数组，无法导入"}), 400

    raw_devices = payload.get("devices")
    if raw_devices is None:
        raw_devices = []
    if not isinstance(raw_devices, list):
        return jsonify({"error": "devices 必须是数组"}), 400

    raw_project = payload.get("project")
    if raw_project is None:
        raw_project = {}
    if not isinstance(raw_project, dict):
        return jsonify({"error": "project 必须是对象"}), 400

    # 1) 先备份（破坏性操作前留退路）
    backup_name = snapshot_current()

    # 2) 节点：整体覆盖
    imported_nodes = _collect_nodes(raw_nodes)
    save_nodes(imported_nodes)

    # 3) 器件库：整体覆盖
    imported_devices = [d for d in raw_devices if isinstance(d, dict)]
    save_devices(imported_devices)

    # 4) 项目元信息：整体覆盖（顶层其它键如 manual_additions 原样保留）
    file_view = load_project_file()
    file_view["project"] = raw_project
    file_view["schema_version"] = SCHEMA_VERSION
    if isinstance(payload.get("manual_additions"), list):
        file_view["manual_additions"] = payload["manual_additions"]
    save_project_file(file_view)
    try:
        from core.flow_draw import bump_canvas_revision
        bump_canvas_revision("flow")
    except Exception:
        pass

    return jsonify({
        "ok": True,
        "backup": backup_name,
        "imported": {"nodes": len(imported_nodes), "devices": len(imported_devices)},
        "project": assemble_project(),
    }), 200
