"""器件库 CRUD 后端 API（phase3-update2-003）。

在 /api/devices 前缀下提供五个端点：创建、列表、单查、更新、删除。
数据持久化到 data/devices.json（JSON 数组，UTF-8），读写走 core.data_store。

device_id 由后端分配（"DV-" + 递增整数），**一经分配不可修改** —— 它被
node.executors[].device_id / node.detections[].device_id 引用，改名会让引用悬空。

字段宽松处理：除 category（只有 field/system 两值）外一律不做白名单校验。
name 也允许为空（用户可能就是先建一行再补名字）。
"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, jsonify, request

from core.data_store import load_devices, save_devices
from core.schema import DEVICE_CATEGORIES, Device

device_bp = Blueprint("device_bp", __name__, url_prefix="/api/devices")

_ID_PREFIX = "DV-"
# 可由请求体覆盖的字段（device_id 不在其中：不可改）
_FIELDS = (
    "category",
    "name",
    "type",
    "model",
    "quantity",
    "parameters",
    "control_mode",
    "signal_alias",
    "signal_type",
    "notes",
)


def _as_str(value: Any) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return str(value)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_quantity(value: Any) -> int:
    """数量：非数字或 <1 时回落为 1（器件至少有一件）。"""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 1
    return n if n >= 1 else 1


def _clean(raw: Any) -> dict[str, Any]:
    """收敛为 schema.Device 的字段集：多余键丢弃、缺失键补默认。"""
    r = _as_dict(raw)
    base = Device().to_dict()
    for key in _FIELDS:
        if key not in r:
            continue
        if key == "parameters":
            base[key] = _as_dict(r[key])
        elif key == "quantity":
            base[key] = _as_quantity(r[key])
        else:
            base[key] = _as_str(r[key])
    base["device_id"] = _as_str(r.get("device_id"))
    return base


def _next_device_id(devices: list[dict[str, Any]]) -> str:
    """下一个 device_id：扫描已有 ID 取最大序号 + 1（空库从 DV-1 开始）。"""
    top = 0
    for d in devices:
        did = d.get("device_id") if isinstance(d, dict) else None
        if not isinstance(did, str) or not did.startswith(_ID_PREFIX):
            continue
        suffix = did[len(_ID_PREFIX):]
        if suffix.isdigit():
            top = max(top, int(suffix))
    return f"{_ID_PREFIX}{top + 1}"


def _find(devices: list[dict[str, Any]], device_id: str) -> dict[str, Any] | None:
    for d in devices:
        if isinstance(d, dict) and d.get("device_id") == device_id:
            return d
    return None


def _bad_category(payload: dict[str, Any]):
    """category 是只含两个值的结构枚举（不像 type 是开放领域类型），值得校验。"""
    if "category" in payload and payload["category"] not in DEVICE_CATEGORIES:
        return "非法的字段: category，应为 " + "|".join(DEVICE_CATEGORIES)
    return None


@device_bp.route("/", methods=["POST"], strict_slashes=False)
def create_device():
    """新建器件：分配 device_id → 落盘 → 返回 201 与完整器件。"""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "请求体必须是 JSON 对象"}), 400
    bad = _bad_category(payload)
    if bad:
        return jsonify({"error": bad}), 400

    devices = load_devices()
    device = _clean(payload)
    device["device_id"] = _next_device_id(devices)  # 忽略请求体里给的 id
    if device["category"] not in DEVICE_CATEGORIES:
        device["category"] = "field"
    devices.append(device)
    save_devices(devices)
    return jsonify(device), 201


@device_bp.route("/", methods=["GET"], strict_slashes=False)
def list_devices():
    """列出全部器件；无数据时返回空数组。"""
    return jsonify(load_devices()), 200


@device_bp.route("/<device_id>", methods=["GET"])
def get_device(device_id: str):
    """按 device_id 取单个器件；不存在返回 404。"""
    device = _find(load_devices(), device_id)
    if device is None:
        return jsonify({"error": f"器件不存在: {device_id}"}), 404
    return jsonify(device), 200


@device_bp.route("/<device_id>", methods=["PUT"])
def update_device(device_id: str):
    """部分更新器件；device_id 不可改；不存在返回 404。"""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "请求体必须是 JSON 对象"}), 400
    bad = _bad_category(payload)
    if bad:
        return jsonify({"error": bad}), 400

    devices = load_devices()
    device = _find(devices, device_id)
    if device is None:
        return jsonify({"error": f"器件不存在: {device_id}"}), 404

    merged = dict(device)
    for key, value in payload.items():
        if key in ("device_id", "id"):
            continue  # ID 不可改
        if key not in _FIELDS:
            continue  # 未知键忽略
        merged[key] = value
    cleaned = _clean(merged)
    cleaned["device_id"] = device_id
    if cleaned["category"] not in DEVICE_CATEGORIES:
        cleaned["category"] = "field"
    device.clear()
    device.update(cleaned)
    save_devices(devices)
    return jsonify(device), 200


@device_bp.route("/<device_id>", methods=["DELETE"])
def delete_device(device_id: str):
    """删除器件；不存在返回 404。

    不阻断删除：引用它的节点由前端负责把 device_id 置空（保留镜像值），
    避免留下悬空引用。
    """
    devices = load_devices()
    device = _find(devices, device_id)
    if device is None:
        return jsonify({"error": f"器件不存在: {device_id}"}), 404
    devices.remove(device)
    save_devices(devices)
    return jsonify({"deleted": True}), 200
