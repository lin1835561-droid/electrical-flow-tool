"""要料打底、硬校验和 CSV 导出。/api/parts/draft|check|export。"""

from __future__ import annotations

import os
from typing import Any, Optional

from flask import Blueprint, Response, jsonify, request

from core.parts_check import check_parts
from core.parts_draft import draft_parts, load_rules
from core.parts_export import draft_to_csv
from core.parts_library import load_library

parts_bp = Blueprint("parts_bp", __name__, url_prefix="/api/parts")


def _payload() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if isinstance(payload, list):
        return {"flow": payload}
    if isinstance(payload, dict):
        return payload
    return {}


def _lib_path(payload: dict[str, Any]) -> str:
    return (
        payload.get("lib_dir")
        or request.args.get("lib_dir")
        or os.environ.get("ELECTRICAL_PARTS_LIB_DIR")
        or ""
    )


def _rules_path(payload: dict[str, Any]) -> Optional[str]:
    return (
        payload.get("rules_path")
        or request.args.get("rules_path")
        or os.environ.get("ELECTRICAL_PARTS_RULES_PATH")
        or None
    )


def _load(payload: dict[str, Any]):
    lib_path = _lib_path(payload)
    if not lib_path:
        raise FileNotFoundError("未指定器件库。请传 lib_dir，或设置 ELECTRICAL_PARTS_LIB_DIR")
    library = load_library(lib_path, payload.get("column_map") if isinstance(payload.get("column_map"), dict) else None)
    rules = load_rules(_rules_path(payload))
    return library, rules


@parts_bp.route("/draft", methods=["POST"])
def post_draft():
    payload = _payload()
    flow = payload.get("flow", payload.get("nodes"))
    if flow is None:
        return jsonify({"error": "请求体需要 flow 或 nodes"}), 400
    try:
        library, rules = _load(payload)
        draft = draft_parts(flow, library, rules, payload.get("resolutions"))
    except (OSError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(draft)


@parts_bp.route("/check", methods=["POST"])
def post_check():
    payload = _payload()
    try:
        library, rules = _load(payload)
    except (OSError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    target = payload.get("draft") if isinstance(payload.get("draft"), dict) else payload
    report = check_parts(target, library, rules, payload.get("pending_decisions"))
    return jsonify(report)


@parts_bp.route("/export", methods=["POST"])
def post_export():
    payload = _payload()
    draft = payload.get("draft") if isinstance(payload.get("draft"), dict) else None
    if draft is None:
        flow = payload.get("flow", payload.get("nodes"))
        if flow is None:
            return jsonify({"error": "请求体需要 draft，或 flow 以便先打底再导出"}), 400
        try:
            library, rules = _load(payload)
            draft = draft_parts(flow, library, rules, payload.get("resolutions"))
        except (OSError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 400
    csv_text = draft_to_csv(draft)
    return Response(
        csv_text,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=parts_list.csv"},
    )
