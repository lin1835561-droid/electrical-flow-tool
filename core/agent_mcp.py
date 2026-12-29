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
from core.flow_draw import check_flowchart, get_flow_spec, patch_flowchart, write_flowchart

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
    {
        "name": "get_flow_spec",
        "description": "获取画流程图的规范、示例和硬规矩。先听完口述，用户确认开始画之后才能改画布。缺的信息按同类打包问。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "write_flowchart",
        "description": "用户确认开始画之后，把整张流程图写入当前画布。会先自动备份，再规整节点、自动排版并体检。confirmed 必须为 true。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "confirmed": {"type": "boolean"},
                "project": {"type": "object"},
                "nodes": {"type": "array"},
                "devices": {"type": "array"},
            },
            "required": ["confirmed", "nodes"],
        },
    },
    {
        "name": "patch_flowchart",
        "description": "用户确认后增量修改当前流程图：批量增删改节点、调整连线、更新项目信息。写前自动备份，缺坐标的节点会补排版。confirmed 必须为 true。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "confirmed": {"type": "boolean"},
                "add_nodes": {"type": "array"},
                "update_nodes": {"type": "array"},
                "delete_nodes": {"type": "array"},
                "connections": {"type": "array"},
                "remove_connections": {"type": "array"},
                "project": {"type": "object"},
                "relayout": {"type": "boolean"},
            },
            "required": ["confirmed"],
        },
    },
    {
        "name": "check_flowchart",
        "description": "随时体检当前流程图，返回结构问题和按类别归纳的待补信息。",
        "inputSchema": {"type": "object", "properties": {}},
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
    if name == "get_flow_spec":
        return _text_result(get_flow_spec())
    if name == "write_flowchart":
        return _text_result(write_flowchart(args))
    if name == "patch_flowchart":
        return _text_result(patch_flowchart(args))
    if name == "check_flowchart":
        return _text_result(check_flowchart())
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
                    "你已接入电气流程工具。本插件同时支持「口述/文字画流程图」和「按当前流程图出要料清单」，"
                    "按用户意图选择入口。"
                    "画图：先调用 get_flow_spec。先听完口述，用户明确确认「开始画」之前严禁修改画布。"
                    "确认后调用 write_flowchart 或 patch_flowchart，confirmed 必须为 true。"
                    "能确定的先画完，缺失信息按同类打包问，不要缺一个字段问一轮。随时可用 check_flowchart。"
                    "要料：先调用 attach 或 get_stage_context，立刻取得当前环节任务：环节、规则、流程图、器件库位置、上一环节交接。"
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
