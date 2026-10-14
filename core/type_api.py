"""自定义类型库 API。/api/type-library 一份文件，所有工程共用。"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from core.type_library import create_type, delete_type, load_library, update_type

type_bp = Blueprint("type_bp", __name__, url_prefix="/api/type-library")


@type_bp.route("", methods=["GET"], strict_slashes=False)
@type_bp.route("/", methods=["GET"], strict_slashes=False)
def get_library():
    return jsonify(load_library())


@type_bp.route("/<kind>", methods=["POST"])
def post_type(kind: str):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "请求体必须是 JSON 对象"}), 400
    entry = create_type(kind, payload)
    if entry is None:
        return jsonify({"error": "类型名称不能为空；选项字段至少要有一个选项"}), 400
    return jsonify(entry), 201


@type_bp.route("/<kind>/<type_id>", methods=["PUT"])
def put_type(kind: str, type_id: str):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "请求体必须是 JSON 对象"}), 400
    entry = update_type(kind, type_id, payload)
    if entry is None:
        return jsonify({"error": "类型不存在或内容不合法"}), 404
    return jsonify(entry)


@type_bp.route("/<kind>/<type_id>", methods=["DELETE"])
def remove_type(kind: str, type_id: str):
    if not delete_type(kind, type_id):
        return jsonify({"error": "类型不存在"}), 404
    return jsonify({"ok": True})
