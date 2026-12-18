"""探测并尝试启动本机已有的 Agent。不调用云端模型接口。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MCP_SCRIPT = ROOT / "tools" / "agent_mcp.py"

AGENT_SPECS = {
    "codex": {
        "label": "Codex",
        "commands": ["codex", "codex.exe"],
        "windows_paths": [
            Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\codex\codex.exe")),
            Path(os.path.expandvars(r"%APPDATA%\npm\codex.cmd")),
        ],
        "docs_mcp": True,
        "docs_context_in_app": True,
        "docs_note": "官方文档写明 Codex CLI、桌面应用和 IDE 扩展支持 stdio 与 Streamable HTTP MCP，工具调用会出现在其界面中。",
    },
    "workbuddy": {
        "label": "WorkBuddy",
        "commands": ["workbuddy", "workbuddy.exe", "codebuddy", "codebuddy.exe"],
        "windows_paths": [
            Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\WorkBuddy\WorkBuddy.exe")),
            Path(os.path.expandvars(r"%LOCALAPPDATA%\WorkBuddy\WorkBuddy.exe")),
        ],
        "docs_mcp": True,
        "docs_context_in_app": True,
        "docs_note": "官方文档写明可用 stdio MCP（command/args），配置在 ~/.workbuddy/mcp.json 或项目 .workbuddy/mcp.json。本仓库按记忆约定不改 .workbuddy/。",
    },
    "doubao": {
        "label": "豆包工作",
        "commands": ["doubao", "doubao.exe", "Doubao.exe"],
        "windows_paths": [
            Path(os.path.expandvars(r"%LOCALAPPDATA%\Doubao\Doubao.exe")),
            Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\Doubao\Doubao.exe")),
        ],
        "docs_mcp": True,
        "docs_context_in_app": True,
        "docs_note": "官方文档写明自定义连接器支持 STDIO（本地程序）和 HTTP。STDIO 用于本机，HTTP 文档写的是云端程序。",
    },
}


def mcp_stdio_config() -> dict[str, Any]:
    python = sys.executable or "python"
    return {
        "mcpServers": {
            "electrical-flow": {
                "command": python,
                "args": [str(MCP_SCRIPT)],
                "env": {
                    "ELECTRICAL_PARTS_LIB_DIR": os.environ.get("ELECTRICAL_PARTS_LIB_DIR", ""),
                },
            }
        }
    }


def _which(spec: dict[str, Any]) -> str:
    for name in spec["commands"]:
        found = shutil.which(name)
        if found:
            return found
    if os.name == "nt":
        for path in spec["windows_paths"]:
            if path and path.exists():
                return str(path)
    return ""


def probe_agents() -> list[dict[str, Any]]:
    rows = []
    for key, spec in AGENT_SPECS.items():
        path = _which(spec)
        rows.append({
            "id": key,
            "label": spec["label"],
            "installed": bool(path),
            "path": path,
            "docs_mcp": spec["docs_mcp"],
            "docs_context_in_app": spec["docs_context_in_app"],
            "docs_note": spec["docs_note"],
            "verified_on_this_machine": False,
            "context_in_app": "unverified",
        })
    return rows


def launch_agent(agent_id: str) -> dict[str, Any]:
    spec = AGENT_SPECS.get(agent_id)
    if not spec:
        return {
            "ok": False,
            "agent_id": agent_id,
            "reason": "未知的 Agent",
            "context_surface": "system",
            "fallback": "请在本系统窗口查看上下文并回复",
        }
    path = _which(spec)
    config = mcp_stdio_config()
    result = {
        "ok": False,
        "agent_id": agent_id,
        "label": spec["label"],
        "path": path,
        "mcp": config,
        "docs_note": spec["docs_note"],
        "context_surface": "system",
        "verified_on_this_machine": False,
        "hint": "接入后让该 Agent 调用 attach 或 get_stage_context。若其软件里看不到上下文，请在本系统窗口查看和回复。",
    }
    if not path:
        result["reason"] = f"这台电脑上没有找到 {spec['label']} 的可执行文件"
        result["fallback"] = "改用本系统窗口的 API 接入，或先安装并配置该 Agent 的 MCP"
        return result
    try:
        if agent_id == "codex":
            subprocess.Popen(
                [path],
                cwd=str(ROOT),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        elif os.name == "nt":
            os.startfile(path)  # type: ignore[attr-defined]
        else:
            subprocess.Popen([path], cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        result["ok"] = True
        result["reason"] = f"已尝试启动 {spec['label']}"
        result["context_in_app"] = "unverified"
        result["note"] = "云端或本机都还没有在该 Agent 窗口里逐条核对上下文是否可见。启动成功后，本系统窗口仍保留完整上下文。"
        return result
    except OSError as exc:
        result["reason"] = str(exc)
        result["fallback"] = "启动失败，请在本系统窗口继续"
        return result
