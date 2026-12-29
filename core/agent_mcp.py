"""本机 MCP：stdio 与 HTTP JSON-RPC，不引入第三方 MCP 包。"""

from __future__ import annotations

import json
import sys
from typing import Any, Optional

from core.agent_session import (
    ask_user,
    attach_session,
    load_session,
    public_status,
    search_parts,
    stage_context,
    submit_output,
)

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "electrical-flow-tool", "version": "1.0.0"}


def force_utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8")
        except (OSError, ValueError, AttributeError):
            pass

TOOLS = [
    {
        "name": "attach",
        "description": "主动接入要料工作。若还没有会话就从当前流程图启动；若已在进行，立刻返回当前环节、规则、流程图、器件库位置和上一环节交接。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_name": {"type": "string"},
                "lib_dir": {"type": "string"},
            },
        },
    },
    {
        "name": "get_current_stage",
        "description": "查看当前环节、是否等待回复、结果位置。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_stage_context",
        "description": "读取当前环节所需资料：流程图、本环节规则、器件库、上一环节交接。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "search_parts",
        "description": "在当前器件库中按关键字查找物料，禁止编造编码。",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "ask_user",
        "description": "向工程师提问。系统窗口会显示问题并等待回复。",
        "inputSchema": {
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
        },
    },
    {
        "name": "submit_stage_output",
        "description": "提交当前环节结果。环节 1 交 findings；环节 3 交 resolutions；环节 5 交 summary 和 system_suggestions。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "findings": {"type": "array"},
                "questions": {"type": "array"},
                "resolutions": {"type": "array"},
                "summary": {"type": "string"},
                "system_suggestions": {"type": "array"},
                "complete": {"type": "boolean"},
            },
        },
    },
]


def _text_result(payload: Any) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}]}


def call_tool(name: str, arguments: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    args = arguments or {}
    if name == "attach":
        return _text_result(attach_session(args))
    if name == "get_current_stage":
        return _text_result(public_status(load_session()))
    if name == "get_stage_context":
        session = load_session()
        if not session.get("session_id") or session.get("status") in ("idle",):
            attach_session(args)
        return _text_result(stage_context())
    if name == "search_parts":
        return _text_result(search_parts(str(args.get("query") or "")))
    if name == "ask_user":
        return _text_result(ask_user(str(args.get("question") or "")))
    if name == "submit_stage_output":
        return _text_result(submit_output(args))
    raise ValueError(f"未知工具：{name}")


def handle_rpc(message: dict[str, Any]) -> Optional[dict[str, Any]]:
    method = message.get("method")
    msg_id = message.get("id")
    if method == "notifications/initialized" or (method and method.startswith("notifications/")):
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": (
                    "你已接入电气流程工具。先调用 attach 或 get_stage_context，"
                    "立刻取得当前环节任务：环节、规则、流程图、器件库位置、上一环节交接。"
                    "按返回的当前环节和规则工作。编码只从器件库查。提问用 ask_user。"
                    "不要让用户手写提示词或敲命令。"
                ),
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        try:
            result = call_tool(str(params.get("name") or ""), params.get("arguments") if isinstance(params.get("arguments"), dict) else {})
            return {"jsonrpc": "2.0", "id": msg_id, "result": result}
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {"content": [{"type": "text", "text": str(exc)}], "isError": True},
            }
    if msg_id is None:
        return None
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def _read_message(stdin) -> tuple[Optional[dict[str, Any]], bool]:
    header = stdin.buffer.readline()
    if not header:
        return None, False
    if header.lower().startswith(b"content-length:"):
        length = int(header.split(b":", 1)[1].strip() or 0)
        while True:
            line = stdin.buffer.readline()
            if line in (b"\r\n", b"\n", b""):
                break
        body = stdin.buffer.read(length)
        return json.loads(body.decode("utf-8")), True
    line = header.decode("utf-8").strip()
    if not line:
        return _read_message(stdin)
    return json.loads(line), False


def _write_message(stdout, message: dict[str, Any], framed: bool) -> None:
    raw = json.dumps(message, ensure_ascii=False).encode("utf-8")
    if framed:
        stdout.buffer.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
    else:
        stdout.buffer.write(raw + b"\n")
    stdout.buffer.flush()


def serve_stdio() -> None:
    force_utf8_stdio()
    framed = False
    while True:
        try:
            message, framed_now = _read_message(sys.stdin)
        except (json.JSONDecodeError, ValueError):
            break
        if message is None:
            break
        framed = framed_now
        reply = handle_rpc(message)
        if reply is not None:
            _write_message(sys.stdout, reply, framed)
