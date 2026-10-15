"""节点(Node) CRUD 后端 API。

在 /api/nodes 前缀下提供五个端点：创建、列表、单查、更新、删除。
数据持久化到 config.DATA_DIR/nodes.json（JSON 数组，UTF-8）。
字段与默认值严格取自 core.schema.Node，不引入 pydantic/SQLAlchemy。

phase3-update2-003 起：
    executors[] / detections[] 是**权威字段**（一个节点可有多个并行动作与多个反馈回路）；
    executor / detection 退化为**兼容镜像**（= 数组首元素），由本模块自动维护，
    目的是让只认 v1.0 结构的旧解析器仍然读得到 executor.type。
    旧数据（只有 executor 对象、没有 executors）在**读接口**上现场补成单元素数组，不回写磁盘。
"""

from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from typing import Any, Optional

from flask import Blueprint, jsonify, request

import config
from core.schema import (
    NODE_TYPES,
    Node,
    clean_executor_spec,
    clean_field_bag,
    normalize_detection,
    normalize_io_config,
    normalize_motion,
    split_sensor_executors,
    upgrade_loaded_node,
)

node_bp = Blueprint("node_bp", __name__, url_prefix="/api/nodes")

# 可选字段：不提供则沿用 schema.Node 的默认值
# executor / detection 保留在列，是为了兼容旧客户端的写路径（见 _promote_legacy）
_OPTIONAL_FIELDS = ("function", "executors", "detections", "executor", "detection", "flow", "outcomes", "notes", "canvas")
# 嵌套结构字段：提供的部分键与默认值浅合并，保证字段齐全
_NESTED_FIELDS = ("flow", "executor", "detection", "canvas")
# 数组字段：整体替换，不做合并
_LIST_FIELDS = ("executors", "detections")

# 同一进程内串行化「读整份 → 改一条 → 整份覆盖」。
# 起因：nodes.json 是整份读改写，两个并发写请求交错会写下残片（JSON 尾部多出上一份文档的尾巴），
# 之后读节点解析失败 → 节点全丢、后续请求全 404。Flask 开发服务器默认 threaded=True，真会并发。
# 用 RLock：同一线程里 txn 与 _save_nodes 会嵌套加锁，可重入才不会自己锁死自己。
_NODES_LOCK = threading.RLock()


@contextmanager
def _nodes_txn():
    """把「读 → 改 → 写」包成临界区，避免并发交错写坏文件、以及互相覆盖（丢更新）。"""
    with _NODES_LOCK:
        yield


def _nodes_file() -> str:
    """节点数据文件路径：<config.DATA_DIR>/nodes.json。"""
    return os.path.join(config.DATA_DIR, "nodes.json")


def _load_nodes() -> list[dict[str, Any]]:
    """从 nodes.json 读取节点列表；文件不存在、为空或非数组时返回 []。"""
    path = _nodes_file()
    with _NODES_LOCK:  # 与写入互斥：避免 os.replace 时读句柄还开着（Windows 会直接报错）
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as fh:
            raw = fh.read().strip()
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def load_nodes() -> list[dict[str, Any]]:
    """公开的节点读取入口（供其它模块复用，如 /api/project 的组装视图）。

    **返回已规范化的节点**：executors/detections 一定存在（旧数据现场补齐），
    兼容镜像也一定是最新的。否则导出给 Agent 的 JSON 里，旧节点会缺 executors —— 那是残缺契约。
    与 /api/nodes 的区别：不带 API 便利字段 `id`（那个只服务于画布前端，不属于 Schema）。
    """
    return [_normalize_node(n) for n in _load_nodes()]


def save_nodes(nodes: list[dict[str, Any]]) -> None:
    """公开的节点写入入口：**整体覆盖** nodes.json（供工程导入等功能使用）。

    与逐条 CRUD 不同，这是"整份替换"，调用方负责给出完整列表。
    写入前逐个规范化，保证 executors / detections 与兼容镜像一定是最新的。
    """
    _save_nodes([_normalize_node(n) for n in nodes if isinstance(n, dict)])


def build_imported_node(raw: dict[str, Any], fallback_id: int) -> dict[str, Any]:
    """按 schema.Node 规整一个外部导入的节点：补齐缺失字段、刷新兼容镜像。

    宽容策略：node_id 非整数 → 用 fallback_id；name / type 缺失或非法 → 取默认值。
    `canvas`（编辑器画布坐标）一并保留 —— 导入别人的工程文件时，布局跟着一起回来；
    非法坐标由 _clean_canvas 归 None，前端会按网格自动排布。该字段 Agent 应忽略。
    """
    node_id = raw.get("node_id")
    if not isinstance(node_id, int) or isinstance(node_id, bool):
        node_id = fallback_id
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        name = "节点" + str(node_id)
    node_type = raw.get("type")
    if node_type not in NODE_TYPES:
        node_type = "step"
    return _make_node(node_id, name, node_type, raw)


def _save_nodes(nodes: list[dict[str, Any]]) -> None:
    """将节点列表写入 nodes.json（UTF-8、indent=2），必要时创建 data/ 目录。

    先写同目录临时文件、flush+fsync 后再 `os.replace` 原子替换：
    读者要么看到旧的完整内容、要么看到新的完整内容，绝不会读到写了一半的 JSON。
    """
    path = _nodes_file()
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with _NODES_LOCK:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(nodes, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)


def _next_id(nodes: list[dict[str, Any]]) -> int:
    """下一个自增 node_id：当前最大 ID + 1（空列表从 1 开始）。"""
    ids = [n.get("node_id") for n in nodes if isinstance(n, dict)]
    ids = [i for i in ids if isinstance(i, int)]
    return (max(ids) if ids else 0) + 1


def _merge(defaults: Any, provided: Any) -> Any:
    """以默认值为底、用提供的字段做浅合并；provided 非 dict 时原样返回。"""
    if not isinstance(provided, dict) or not isinstance(defaults, dict):
        return provided
    merged = dict(defaults)
    merged.update(provided)
    return merged


# ---------------------------------------------------------------- 数组字段 / 兼容镜像

def _as_str(value: Any) -> str:
    """宽容取值：字符串原样，None → ""，其余转字符串（不抛错）。"""
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    return str(value)


def _as_dict(value: Any) -> dict[str, Any]:
    """宽容取值：是对象则原样，否则给空对象。"""
    return value if isinstance(value, dict) else {}


def _clean_executor(raw: Any) -> dict[str, Any]:
    """收敛为 schema.Executor 的字段集，多余键丢弃、缺失键补空。"""
    r = _as_dict(raw)
    out: dict[str, Any] = {
        "device_id": _as_str(r.get("device_id")),
        "type": _as_str(r.get("type")),
        "model": _as_str(r.get("model")),
        # 没写这个键 = 空。不要用节点名补。
        "device_name": _as_str(r.get("device_name")).strip(),
        "parameters": _as_dict(r.get("parameters")),
        "control_mode": _as_str(r.get("control_mode")),
    }
    # 缺键 = 旧节点，不要补一份空 io_config，否则取袋机伺服会被洗掉「脉冲控制」的旧口径。
    if "io_config" in r:
        cfg = normalize_io_config(r.get("io_config"))
        if cfg is not None:
            out["io_config"] = cfg
    # 没填运行方式就不要写出 motion。旧伺服保持原样，点数也不变。
    motion = normalize_motion(r.get("motion")) if "motion" in r else None
    if motion is not None:
        out["motion"] = motion
    # 按类型的可选字段、自定义字段值。没填就不写，避免把旧执行器洗出空对象。
    spec = clean_executor_spec(r.get("spec")) if "spec" in r else None
    if spec is not None:
        out["spec"] = spec
    fields = clean_field_bag(r.get("fields")) if "fields" in r else None
    if fields is not None:
        out["fields"] = fields
    return out


def _clean_detection(raw: Any) -> dict[str, Any]:
    """收敛为 schema.Detection 的字段集，并做 v1.14 类型迁移。"""
    return normalize_detection(raw)


def _as_coord(value: Any) -> Optional[int]:
    """宽容取值：整数原样，浮点四舍五入，其余（含 bool / 字符串 / None）→ None。"""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(round(value))
    return None


def _clean_canvas(raw: Any) -> dict[str, Any]:
    """收敛为 schema.CanvasPos 的字段集：x / y 一律是整数或 None。

    ⚠️ 这是**编辑器专用**的画布坐标，不属于电气契约，下游 Agent 读节点时应忽略
    （见 docs/SCHEMA.md §2）。这里只做「脏值不落库」的兜底：字符串 / 布尔 /
    对象等非法值统一归 None，交给前端按网格自动排布。
    """
    r = _as_dict(raw)
    return {"x": _as_coord(r.get("x")), "y": _as_coord(r.get("y"))}


def _has_content(raw: Any) -> bool:
    """一个（旧式的）单对象里是否填了东西 —— 用来决定要不要把它迁成 1 个元素。"""
    if not isinstance(raw, dict):
        return False
    for value in raw.values():
        if isinstance(value, str) and value.strip():
            return True
        if isinstance(value, dict) and value:
            return True
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value:
            return True
        if isinstance(value, list) and value:
            return True
    return False


def _promote_legacy(payload: dict[str, Any]) -> dict[str, Any]:
    """旧客户端只给 `executor`/`detection`（单对象）时，转成单元素数组。

    语义：用这一个替换整个列表（旧前端每次 PUT 都传完整对象，故与"合并"结果等价）。
    """
    out = dict(payload)
    pairs = (("executors", "executor", _clean_executor), ("detections", "detection", _clean_detection))
    for list_key, legacy_key, _cleaner in pairs:
        if legacy_key in out and list_key not in out:
            raw = out.pop(legacy_key)
            out[list_key] = [raw] if _has_content(raw) else []
    return out


def _raw_item_list(node: dict[str, Any], list_key: str, legacy_key: str) -> list[dict[str, Any]]:
    """取出数组或旧式单对象，先不清洗，好让传感器执行器上的信号别名还能迁走。"""
    value = node.get(list_key)
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if list_key in node:
        return []
    legacy = node.get(legacy_key)
    return [legacy] if _has_content(legacy) else []


def _normalize_node(node: dict[str, Any]) -> dict[str, Any]:
    """返回副本：保证 executors/detections 是数组、canvas 是合法坐标，并刷新兼容镜像。"""
    out = dict(node)

    kept, moved = split_sensor_executors(_raw_item_list(node, "executors", "executor"))
    raw_dets = _raw_item_list(node, "detections", "detection")
    out["executors"] = [_clean_executor(item) for item in kept]
    out["detections"] = [_clean_detection(item) for item in raw_dets + moved]
    out["canvas"] = _clean_canvas(node.get("canvas"))

    # 兼容镜像：旧解析器读 executor.type / detection.signal_type 时仍有值
    first_exec = out["executors"][0] if out["executors"] else _clean_executor({})
    first_det = out["detections"][0] if out["detections"] else _clean_detection({})
    out["executor"] = dict(first_exec)
    out["detection"] = dict(first_det)
    upgrade_loaded_node(out)
    return out


def _make_node(node_id: int, name: str, node_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """按 schema.Node 的默认值构造完整节点，再用 payload 中提供的可选字段覆盖。"""
    node = Node(node_id=node_id, name=name, type=node_type).to_dict()
    for key in _OPTIONAL_FIELDS:
        if key not in payload:
            continue
        if key in _LIST_FIELDS:
            node[key] = payload[key]  # 数组整体替换
        elif key in _NESTED_FIELDS:
            node[key] = _merge(node[key], payload[key])
        else:
            node[key] = payload[key]
    return _normalize_node(node)


def _with_id(node: dict[str, Any]) -> dict[str, Any]:
    """复制节点并补充 API 标识字段 id（与 node_id 同值），不改动存储结构。"""
    out = _normalize_node(node)
    out["id"] = out.get("node_id")
    return out


def _find(nodes: list[dict[str, Any]], node_id: int) -> dict[str, Any] | None:
    """按 node_id 查找节点，找不到返回 None。"""
    for node in nodes:
        if node.get("node_id") == node_id:
            return node
    return None


def _bad_list_field(payload: dict[str, Any]):
    """数组字段类型校验：给了但不是数组 → 返回错误文案（否则 None）。"""
    for key in _LIST_FIELDS:
        if key in payload and not isinstance(payload[key], list):
            return f"非法的字段: {key}，应为数组"
    return None


@node_bp.route("/", methods=["POST"], strict_slashes=False)
def create_node():
    """创建节点：校验必需字段 → 分配自增 ID → 落盘 → 返回 201 与完整节点。"""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "请求体必须是 JSON 对象"}), 400
    if not isinstance(payload.get("name"), str) or not payload["name"].strip():
        return jsonify({"error": "缺少或非法的必需字段: name"}), 400
    if payload.get("type") not in NODE_TYPES:
        return jsonify({"error": "非法的必需字段: type，应为 " + "|".join(NODE_TYPES)}), 400
    bad = _bad_list_field(payload)
    if bad:
        return jsonify({"error": bad}), 400

    payload = _promote_legacy(payload)
    with _nodes_txn():
        nodes = _load_nodes()
        node = _make_node(_next_id(nodes), payload["name"], payload["type"], payload)
        nodes.append(node)
        _save_nodes(nodes)
    return jsonify(_with_id(node)), 201


@node_bp.route("/", methods=["GET"], strict_slashes=False)
def list_nodes():
    """列出所有节点；无数据时返回空数组。"""
    return jsonify([_with_id(n) for n in _load_nodes()]), 200


@node_bp.route("/<int:node_id>", methods=["GET"])
def get_node(node_id: int):
    """获取指定 ID 的节点；不存在返回 404。"""
    node = _find(_load_nodes(), node_id)
    if node is None:
        return jsonify({"error": f"节点不存在: {node_id}"}), 404
    return jsonify(_with_id(node)), 200


@node_bp.route("/<int:node_id>", methods=["PUT"])
def update_node(node_id: int):
    """部分更新节点：只覆盖请求体中提供的字段，node_id 不可改；不存在返回 404。"""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "请求体必须是 JSON 对象"}), 400
    if "name" in payload and (not isinstance(payload["name"], str) or not payload["name"].strip()):
        return jsonify({"error": "非法的字段: name"}), 400
    if "type" in payload and payload["type"] not in NODE_TYPES:
        return jsonify({"error": "非法的字段: type，应为 " + "|".join(NODE_TYPES)}), 400
    bad = _bad_list_field(payload)
    if bad:
        return jsonify({"error": bad}), 400

    payload = _promote_legacy(payload)
    with _nodes_txn():
        nodes = _load_nodes()
        node = _find(nodes, node_id)
        if node is None:
            return jsonify({"error": f"节点不存在: {node_id}"}), 404
        for key, value in payload.items():
            if key in ("node_id", "id"):
                continue  # ID 不可改
            if key in _LIST_FIELDS:
                node[key] = value  # 数组整体替换
            else:
                node[key] = _merge(node[key], value) if key in _NESTED_FIELDS and key in node else value

        # 落盘前统一收敛：字段集规范化 + 刷新兼容镜像
        normalized = _normalize_node(node)
        node.clear()
        node.update(normalized)
        _save_nodes(nodes)
    return jsonify(_with_id(node)), 200


@node_bp.route("/<int:node_id>", methods=["DELETE"])
def delete_node(node_id: int):
    """删除指定 ID 的节点；不存在返回 404。"""
    with _nodes_txn():
        nodes = _load_nodes()
        node = _find(nodes, node_id)
        if node is None:
            return jsonify({"error": f"节点不存在: {node_id}"}), 404
        nodes.remove(node)
        _save_nodes(nodes)
    return jsonify({"deleted": True}), 200
