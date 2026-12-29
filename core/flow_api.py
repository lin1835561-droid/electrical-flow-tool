"""画布版本、备份恢复、口述画图的 HTTP 接口。"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from core.flow_draw import (
    canvas_revision,
    check_flowchart,
    draw_from_text,
    get_flow_spec,
    patch_flowchart,
    restore_last_backup,
    write_flowchart,
)
from core.transfer_api import list_backups

flow_bp = Blueprint("flow_bp", __name__, url_prefix="/api")


def _payload() -> dict:
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


@flow_bp.route("/canvas/revision", methods=["GET"])
def get_revision():
    return jsonify(canvas_revision())


@flow_bp.route("/backups", methods=["GET"])
def get_backups():
    items = list_backups()
    return jsonify({"backups": items, "latest": items[0]["name"] if items else ""})


@flow_bp.route("/backups/restore", methods=["POST"])
def post_restore():
    payload = _payload()
    try:
        return jsonify(restore_last_backup(str(payload.get("name") or "")))
    except (OSError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400


@flow_bp.route("/flow/spec", methods=["GET"])
def get_spec():
    return jsonify(get_flow_spec())


@flow_bp.route("/flow/check", methods=["GET"])
def get_check():
    return jsonify(check_flowchart())


@flow_bp.route("/flow/write", methods=["POST"])
def post_write():
    try:
        return jsonify(write_flowchart(_payload()))
    except (OSError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400


@flow_bp.route("/flow/patch", methods=["POST"])
def post_patch():
    try:
        return jsonify(patch_flowchart(_payload()))
    except (OSError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400


@flow_bp.route("/flow/draw-from-text", methods=["POST"])
def post_draw_from_text():
    try:
        return jsonify(draw_from_text(_payload()))
    except (OSError, ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400
