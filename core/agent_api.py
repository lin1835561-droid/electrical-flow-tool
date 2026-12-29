"""要料 Agent 接入：启动、上下文、回复、MCP HTTP。"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from core.agent_launch import mcp_stdio_config, probe_agents, start_local_agent_work
from core.agent_mcp import handle_rpc
from core.agent_session import (
    attach_session,
    load_session,
    public_status,
    reply_user,
    resolve_lib_dir,
    save_task_files,
    search_parts,
    stage_context,
    start_session,
    submit_output,
    ask_user,
    record_launch,
)

agent_bp = Blueprint("agent_bp", __name__, url_prefix="/api/agent")


def _payload() -> dict:
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


@agent_bp.route("/session", methods=["GET"])
def get_session():
    return jsonify(public_status(load_session()))


@agent_bp.route("/start", methods=["POST"])
def post_start():
    payload = _payload()
    agent_id = payload.get("agent_name") or payload.get("agent") or "api"
    launch = {}
    if agent_id in ("codex", "workbuddy", "doubao"):
        payload["mode"] = "local_agent"
        payload["agent_name"] = agent_id
        payload["context_surface"] = "system"
    try:
        if not payload.get("lib_dir"):
            payload["lib_dir"] = resolve_lib_dir()
        status = start_session(payload)
        if agent_id in ("codex", "workbuddy", "doubao"):
            launch = start_local_agent_work(agent_id)
            status = record_launch(launch)
        status["agents"] = probe_agents()
        status["mcp"] = mcp_stdio_config()
        status["task"] = status.get("task") or load_session().get("task") or {}
        return jsonify(status)
    except (OSError, ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400


@agent_bp.route("/attach", methods=["POST"])
def post_attach():
    try:
        return jsonify(attach_session(_payload()))
    except (OSError, ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400


@agent_bp.route("/task", methods=["GET"])
def get_task():
    try:
        session = load_session()
        if not session.get("session_id") or session.get("status") == "idle":
            attach_session({})
        return jsonify(save_task_files())
    except (OSError, ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400


@agent_bp.route("/context", methods=["GET"])
def get_context():
    try:
        session = load_session()
        if not session.get("session_id") or session.get("status") == "idle":
            attach_session({})
        return jsonify(stage_context())
    except (OSError, ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400


@agent_bp.route("/submit", methods=["POST"])
def post_submit():
    try:
        return jsonify(submit_output(_payload()))
    except (OSError, ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400


@agent_bp.route("/ask", methods=["POST"])
def post_ask():
    payload = _payload()
    try:
        return jsonify(ask_user(str(payload.get("question") or ""), payload))
    except (OSError, ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400


@agent_bp.route("/reply", methods=["POST"])
def post_reply():
    payload = _payload()
    try:
        return jsonify(reply_user(str(payload.get("text") or payload.get("reply") or "")))
    except (OSError, ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400


@agent_bp.route("/parts", methods=["GET"])
def get_parts():
    try:
        return jsonify(search_parts(request.args.get("q") or request.args.get("query") or ""))
    except (OSError, ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400


@agent_bp.route("/agents", methods=["GET"])
def get_agents():
    return jsonify({"agents": probe_agents(), "mcp": mcp_stdio_config()})


@agent_bp.route("/mcp", methods=["POST"])
def post_mcp():
    message = request.get_json(silent=True)
    if not isinstance(message, dict):
        return jsonify({"error": "请求体必须是 JSON-RPC 对象"}), 400
    reply = handle_rpc(message)
    if reply is None:
        return ("", 204)
    return jsonify(reply)
