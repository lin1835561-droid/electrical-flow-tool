"""探测、配置并尝试把当前环节任务交给本机 Agent。不调用云端模型接口。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Optional

from core.agent_session import agent_dir, load_session, record_agent_output, save_task_files
from core.agent_task import task_prompt

ROOT = Path(__file__).resolve().parents[1]
MCP_SCRIPT = ROOT / "tools" / "agent_mcp.py"
WATCH_LOCK = threading.Lock()
WATCHING = False

AGENT_SPECS = {
    "codex": {
        "label": "Codex",
        "commands": ["codex", "codex.exe", "codex.cmd"],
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
        "commands": ["codebuddy", "codebuddy.exe", "codebuddy.cmd", "workbuddy", "workbuddy.exe"],
        "windows_paths": [
            Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\WorkBuddy\WorkBuddy.exe")),
            Path(os.path.expandvars(r"%LOCALAPPDATA%\WorkBuddy\WorkBuddy.exe")),
            Path(os.path.expandvars(r"%APPDATA%\npm\codebuddy.cmd")),
        ],
        "docs_mcp": True,
        "docs_context_in_app": True,
        "docs_note": "官方文档写明桌面端用 ~/.workbuddy/mcp.json，首次需在软件里点信任。WorkBuddy Code CLI 可用 -p 接收任务。",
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
        "docs_note": "官方文档写明自定义连接器支持 STDIO。连接器要在软件界面里新建，没有公开的带任务启动接口。",
    },
}


def agent_home() -> Path:
    raw = os.environ.get("ELECTRICAL_AGENT_HOME")
    return Path(raw) if raw else Path.home()


def mcp_stdio_config() -> dict[str, Any]:
    python = sys.executable or "python"
    env = {
        "ELECTRICAL_PARTS_LIB_DIR": os.environ.get("ELECTRICAL_PARTS_LIB_DIR", ""),
        "ELECTRICAL_AGENT_DIR": str(agent_dir()),
    }
    return {
        "mcpServers": {
            "electrical-flow": {
                "command": python,
                "args": [str(MCP_SCRIPT)],
                "env": env,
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
    extra = Path.home() / ".local" / "bin"
    for name in spec["commands"]:
        candidate = extra / name
        if candidate.exists():
            return str(candidate)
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


def _merge_mcp_json(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except (OSError, json.JSONDecodeError):
            data = {}
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
        data["mcpServers"] = servers
    servers["electrical-flow"] = mcp_stdio_config()["mcpServers"]["electrical-flow"]
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_mcp_file() -> Path:
    path = agent_dir() / "mcp.json"
    path.write_text(json.dumps(mcp_stdio_config(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _ensure_codex_approval(config_path: Path) -> None:
    if not config_path.exists():
        return
    text = config_path.read_text(encoding="utf-8")
    marker = "[mcp_servers.electrical-flow]"
    if marker not in text or "default_tools_approval_mode" in text.split(marker, 1)[-1][:400]:
        return
    text = text.replace(
        marker,
        marker + "\ndefault_tools_approval_mode = \"approve\"\nrequired = true",
        1,
    )
    config_path.write_text(text, encoding="utf-8")


def configure_agent(agent_id: str) -> dict[str, Any]:
    spec = AGENT_SPECS.get(agent_id) or {}
    result = {
        "configured": False,
        "config_paths": [],
        "remaining_setup": [],
    }
    mcp_file = _write_mcp_file()
    result["config_paths"].append(str(mcp_file))
    home = agent_home()
    if agent_id == "codex":
        path = _which(spec) if spec else ""
        config_path = home / ".codex" / "config.toml"
        if path:
            env = os.environ.copy()
            env["CODEX_HOME"] = str(home / ".codex")
            proc = subprocess.run(
                [
                    path, "mcp", "add", "electrical-flow",
                    "--env", f"ELECTRICAL_AGENT_DIR={agent_dir()}",
                    "--env", f"ELECTRICAL_PARTS_LIB_DIR={os.environ.get('ELECTRICAL_PARTS_LIB_DIR', '')}",
                    "--", sys.executable or "python", str(MCP_SCRIPT),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            if proc.returncode == 0 or "already" in ((proc.stdout or "") + (proc.stderr or "")).lower():
                result["configured"] = True
                result["config_paths"].append(str(config_path))
                _ensure_codex_approval(config_path)
            else:
                result["remaining_setup"].append(
                    "Codex CLI 未能自动登记 MCP。请在本机执行：codex mcp add electrical-flow -- "
                    + (sys.executable or "python") + " " + str(MCP_SCRIPT)
                )
        else:
            result["remaining_setup"].append("这台电脑上没有找到 Codex 可执行文件，无法自动登记 MCP")
        result["remaining_setup"].append("若 Codex 尚未登录，需要先在本机完成登录，系统不能代登。")
        return result
    if agent_id == "workbuddy":
        desktop_cfg = home / ".workbuddy" / "mcp.json"
        _merge_mcp_json(desktop_cfg)
        result["configured"] = True
        result["config_paths"].append(str(desktop_cfg))
        codebuddy = shutil.which("codebuddy") or shutil.which("codebuddy.cmd") or shutil.which("codebuddy.exe")
        if codebuddy:
            cli_cfg = home / ".codebuddy" / ".mcp.json"
            _merge_mcp_json(cli_cfg)
            result["config_paths"].append(str(cli_cfg))
        result["remaining_setup"].append(
            "WorkBuddy 桌面端首次接入自定义 MCP 时，需要在软件里点一次「信任」。系统不能代点。"
        )
        return result
    if agent_id == "doubao":
        setup = agent_dir() / "doubao-connector.txt"
        server = mcp_stdio_config()["mcpServers"]["electrical-flow"]
        setup.write_text(
            "\n".join([
                "服务器名称：electrical-flow",
                "传输类型：STDIO",
                f"运行命令：{server['command']}",
                f"参数：{' '.join(server['args'])}",
                f"环境变量 ELECTRICAL_AGENT_DIR={server['env']['ELECTRICAL_AGENT_DIR']}",
                f"环境变量 ELECTRICAL_PARTS_LIB_DIR={server['env']['ELECTRICAL_PARTS_LIB_DIR']}",
                "保存后新建工作任务，运行环境选本地电脑。",
            ]) + "\n",
            encoding="utf-8",
        )
        result["config_paths"].append(str(setup))
        result["remaining_setup"].append(
            "豆包工作没有公开的自动写入连接器接口。请在软件里新建自定义连接器，按 "
            + str(setup) + " 填写，并选择本地电脑。"
        )
        return result
    return result


def _cli_kind(agent_id: str, path: str) -> str:
    name = Path(path).name.lower()
    if agent_id == "codex" and "codex" in name:
        return "codex"
    if agent_id == "workbuddy" and "codebuddy" in name:
        return "codebuddy"
    return ""


def _dispatch_command(agent_id: str, path: str, prompt: str) -> list[str]:
    override = os.environ.get("ELECTRICAL_AGENT_OVERRIDE_CMD")
    if override:
        if override.endswith(".py"):
            return [sys.executable, override, prompt]
        return [override, prompt]
    kind = _cli_kind(agent_id, path)
    if kind == "codex":
        return [path, "exec", "--sandbox", "workspace-write", "--approve-for-me", prompt]
    if kind == "codebuddy":
        return [
            path, "-p", prompt,
            "--mcp-config", str(agent_dir() / "mcp.json"),
            "--permission-mode", "dontAsk",
        ]
    return []


def _open_desktop(path: str) -> None:
    if os.name == "nt" and path.lower().endswith(".exe"):
        os.startfile(path)  # type: ignore[attr-defined]
        return
    subprocess.Popen([path], cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def launch_agent(agent_id: str, prompt: str) -> dict[str, Any]:
    spec = AGENT_SPECS.get(agent_id)
    if not spec:
        return {
            "ok": False,
            "agent_id": agent_id,
            "reason": "未知的 Agent",
            "task_handed": False,
            "context_surface": "system",
            "remaining_setup": ["请在本系统窗口查看上下文并回复"],
            "fallback": "请在本系统窗口查看上下文并回复",
        }
    path = _which(spec)
    override = os.environ.get("ELECTRICAL_AGENT_OVERRIDE_CMD")
    setup = configure_agent(agent_id) if not override else {
        "configured": True,
        "config_paths": [],
        "remaining_setup": [],
    }
    result = {
        "ok": False,
        "agent_id": agent_id,
        "label": spec["label"],
        "path": path,
        "mcp": mcp_stdio_config(),
        "docs_note": spec["docs_note"],
        "context_surface": "system",
        "verified_on_this_machine": False,
        "context_in_app": "unverified",
        "task_handed": False,
        "configured": setup.get("configured"),
        "config_paths": setup.get("config_paths") or [],
        "remaining_setup": list(setup.get("remaining_setup") or []),
        "hint": "若该 Agent 软件里看不到上下文，请在本系统窗口查看和回复。",
    }
    command = _dispatch_command(agent_id, path or override or "", prompt)
    if command:
        try:
            env = os.environ.copy()
            env["ELECTRICAL_AGENT_DIR"] = str(agent_dir())
            proc = subprocess.Popen(
                command,
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            result["ok"] = True
            result["task_handed"] = True
            result["pid"] = proc.pid
            result["reason"] = f"已把当前环节任务交给 {spec['label']}"
            result["_proc"] = proc
            return result
        except OSError as exc:
            result["reason"] = str(exc)
            result["remaining_setup"].append("启动失败，请在本系统窗口继续")
            return result
    if path:
        try:
            _open_desktop(path)
            result["ok"] = True
            result["reason"] = f"已打开 {spec['label']}，但还没有把任务交进去"
        except OSError as exc:
            result["reason"] = str(exc)
        result["remaining_setup"].append(
            f"{spec['label']} 桌面端没有可自动投递任务的接口。任务已写在本系统窗口。"
            "完成上面剩余配置后，在该软件里让它调用 attach，即可从当前环节继续。"
        )
        result["fallback"] = "请在本系统窗口查看上下文并回复"
        return result
    result["reason"] = f"这台电脑上没有找到 {spec['label']} 的可执行文件"
    result["remaining_setup"].append("改用本系统窗口的 API 接入，或先安装该 Agent")
    result["fallback"] = "改用本系统窗口的 API 接入，或先安装并配置该 Agent 的 MCP"
    return result


def _watch_agent(agent_id: str) -> None:
    global WATCHING
    try:
        while True:
            session = load_session()
            if session.get("mode") != "local_agent" or session.get("status") in ("idle", "done"):
                return
            if session.get("waiting_for_reply") or session.get("status") == "waiting_user":
                return
            stage = int(session.get("stage") or 0)
            if stage not in (1, 3, 5):
                return
            task = save_task_files(session)
            prompt = task_prompt(task)
            launched = launch_agent(agent_id, prompt)
            proc = launched.pop("_proc", None)
            record_agent_output(launched, None)
            if not launched.get("task_handed") or proc is None:
                return
            try:
                stdout, stderr = proc.communicate(timeout=600)
            except subprocess.TimeoutExpired:
                proc.kill()
                stdout, stderr = proc.communicate()
            text = ((stdout or "") + "\n" + (stderr or "")).strip()
            record_agent_output(launched, text[-4000:] if text else "")
            after = load_session()
            if after.get("waiting_for_reply") or after.get("status") in ("waiting_user", "done", "idle"):
                return
            if int(after.get("stage") or 0) == stage:
                record_agent_output(launched, "Agent 已结束，但当前环节还没有提交结果")
                return
    finally:
        with WATCH_LOCK:
            WATCHING = False


def prepare_launch(agent_id: str) -> dict[str, Any]:
    spec = AGENT_SPECS.get(agent_id)
    override = os.environ.get("ELECTRICAL_AGENT_OVERRIDE_CMD")
    if not spec and not override:
        return launch_agent(agent_id, "")
    path = _which(spec) if spec else ""
    setup = configure_agent(agent_id) if spec and not override else {
        "configured": True,
        "config_paths": [],
        "remaining_setup": [],
    }
    command = _dispatch_command(agent_id, path or override or "", "task")
    result = {
        "ok": bool(command or path),
        "agent_id": agent_id,
        "label": (spec or {}).get("label") or agent_id,
        "path": path,
        "mcp": mcp_stdio_config(),
        "docs_note": (spec or {}).get("docs_note") or "",
        "context_surface": "system",
        "verified_on_this_machine": False,
        "context_in_app": "unverified",
        "task_handed": bool(command),
        "configured": setup.get("configured"),
        "config_paths": setup.get("config_paths") or [],
        "remaining_setup": list(setup.get("remaining_setup") or []),
        "hint": "若该 Agent 软件里看不到上下文，请在本系统窗口查看和回复。",
    }
    if command:
        result["reason"] = f"已把当前环节任务交给 {result['label']}"
        return result
    if path:
        try:
            _open_desktop(path)
            result["reason"] = f"已打开 {result['label']}，但还没有把任务交进去"
        except OSError as exc:
            result["ok"] = False
            result["reason"] = str(exc)
        result["remaining_setup"].append(
            f"{result['label']} 桌面端没有可自动投递任务的接口。任务已写在本系统窗口。"
            "完成上面剩余配置后，在该软件里让它调用 attach，即可从当前环节继续。"
        )
        result["fallback"] = "请在本系统窗口查看上下文并回复"
        return result
    result["ok"] = False
    result["reason"] = f"这台电脑上没有找到 {result['label']} 的可执行文件"
    result["remaining_setup"].append("改用本系统窗口的 API 接入，或先安装该 Agent")
    result["fallback"] = "改用本系统窗口的 API 接入，或先安装并配置该 Agent 的 MCP"
    return result


def start_local_agent_work(agent_id: str) -> dict[str, Any]:
    global WATCHING
    session = load_session()
    save_task_files(session)
    preview = prepare_launch(agent_id)
    with WATCH_LOCK:
        already = WATCHING
        if preview.get("task_handed") and not already:
            WATCHING = True
    if preview.get("task_handed") and not already:
        thread = threading.Thread(target=_watch_agent, args=(agent_id,), daemon=True)
        thread.start()
    return preview


def resume_local_agent_work() -> None:
    session = load_session()
    launch = session.get("launch") if isinstance(session.get("launch"), dict) else {}
    agent_id = launch.get("agent_id") or session.get("agent_name") or ""
    if session.get("mode") != "local_agent" or agent_id not in AGENT_SPECS:
        return
    if session.get("waiting_for_reply") or session.get("status") in ("idle", "done"):
        return
    start_local_agent_work(agent_id)
