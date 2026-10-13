"""项目级持久化（project.json / devices.json 的读写 + /api/project 的组装视图）。

文件分工（phase3-update2-003 起）：
    data/project.json  ← 项目元信息（project / manual_additions …），本模块负责
    data/devices.json  ← 器件库（device_id / category / name / type / model / quantity…），本模块负责
    data/nodes.json    ← 节点数组，core.node_api 负责

/api/project 返回的是**组装视图**：project + devices + nodes + manual_additions。
其中 devices / nodes 是读取时现场从各自文件拼进来的 —— project.json 文件本身
**不落** nodes / devices，避免同一份数据存两处、两边不一致。
为此 save_project_file() 在写盘前会剔除这两个组装键。

文件缺失 / 为空 / 解析失败时一律回落到 core.schema.empty_project()，保证接口永不 500。
"""

from __future__ import annotations

import json
import os
from typing import Any

import config
from core.node_api import load_nodes
from core.schema import SCHEMA_VERSION, empty_project

# 组装键：只在 /api/project 的返回体里出现，不写进 project.json 文件
ASSEMBLED_KEYS = ("devices", "nodes")


def project_file() -> str:
    """项目数据文件路径：<config.PROJECT_JSON>（默认 data/project.json）。"""
    return config.PROJECT_JSON


def devices_file() -> str:
    """器件库文件路径：<config.DATA_DIR>/devices.json。"""
    return os.path.join(config.DATA_DIR, "devices.json")


def _read_json(path: str, fallback: Any) -> Any:
    """读一个 JSON 文件；不存在 / 为空 / 非法 / 类型不符 → 返回 fallback。"""
    if not os.path.exists(path):
        return fallback
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = fh.read().strip()
    except OSError:
        return fallback
    if not raw:
        return fallback
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return fallback
    if type(data) is not type(fallback):
        return fallback
    return data


def _write_json(path: str, data: Any) -> None:
    """把 JSON 写盘（UTF-8、indent=2），必要时创建目录。"""
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def _normalize(data: dict[str, Any]) -> dict[str, Any]:
    """补齐顶层必备键，且保证 project 是对象、devices/nodes/manual_additions 是数组。"""
    result = empty_project()
    result.update(data)
    if not isinstance(result.get("project"), dict):
        result["project"] = {}
    for key in ("devices", "nodes", "manual_additions"):
        if not isinstance(result.get(key), list):
            result[key] = []
    # 文件里可能还写着旧版本号（例如 1.6）。读出来一律改成当前版本，缺的字段由节点升级补上。
    result["schema_version"] = SCHEMA_VERSION
    return result


# ---------------------------------------------------------------- project.json

def load_project_file() -> dict[str, Any]:
    """读取 project.json 的**文件视图**（含空的 devices/nodes 占位键，实体由组装时填入）。

    磁盘上的 schema_version 若是旧号，读入时改成当前版本并写回。没有这个文件时不新建。
    """
    path = project_file()
    existed = os.path.exists(path)
    raw = _read_json(path, {})
    stored = raw.get("schema_version") if isinstance(raw, dict) else None
    data = _normalize(raw if isinstance(raw, dict) else {})
    if existed and stored != SCHEMA_VERSION:
        save_project_file(data)
    return data


def save_project_file(data: dict[str, Any]) -> dict[str, Any]:
    """写 project.json：剔除 devices / nodes 这两个组装键后再落盘。版本号一律写当前值。"""
    payload = {k: v for k, v in data.items() if k not in ASSEMBLED_KEYS}
    payload["schema_version"] = SCHEMA_VERSION
    _write_json(project_file(), payload)
    return payload


def merge_project_fields(fields: dict[str, Any]) -> dict[str, Any]:
    """把 fields 浅合并进 project 对象（其余顶层键原样保留），落盘后返回组装视图。"""
    data = load_project_file()
    project = data.get("project")
    if not isinstance(project, dict):
        project = {}
    project.update(fields)
    data["project"] = project
    save_project_file(data)
    return assemble_project()


# ---------------------------------------------------------------- devices.json

def load_devices() -> list[dict[str, Any]]:
    """读取器件库；文件不存在 / 为空 / 非数组 → 空数组。"""
    data = _read_json(devices_file(), [])
    return data if isinstance(data, list) else []


def save_devices(devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把器件库写盘（UTF-8、indent=2）。"""
    _write_json(devices_file(), devices)
    return devices


# ---------------------------------------------------------------- 组装视图

def assemble_project() -> dict[str, Any]:
    """拼出 /api/project 的完整返回体：project + devices + nodes + manual_additions。"""
    data = load_project_file()
    data["devices"] = load_devices()
    data["nodes"] = load_nodes()
    return data


def load_full_project() -> dict[str, Any]:
    """兼容旧调用名：/api/project 的 GET 返回体（即组装视图）。"""
    return assemble_project()
