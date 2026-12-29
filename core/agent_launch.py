"""探测、配置并尝试把当前环节任务交给本机 Agent。不调用云端模型接口。"""

from __future__ import annotations

import json
import os
import re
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
        "commands": ["codex.cmd", "codex", "codex.exe", "codex.ps1"],
        "shortcut_names": ["codex"],
        "exe_names": {"codex.exe", "codex.cmd", "codex.ps1"},
        "docs_mcp": True,
        "docs_context_in_app": True,
        "docs_note": "Codex CLI 可以接收任务。若配置加载失败，窗口显示命令返回的原文，不改用户的 Codex 配置。",
    },
    "workbuddy": {
        "label": "WorkBuddy",
        "commands": ["codebuddy.cmd", "codebuddy", "codebuddy.exe", "workbuddy", "workbuddy.exe", "workbuddyai.exe"],
        "shortcut_names": ["workbuddy"],
        "exe_names": {"workbuddy.exe", "workbuddyai.exe", "codebuddy.exe", "codebuddy.cmd"},
        "docs_mcp": True,
        "docs_context_in_app": True,
        "docs_note": "从开始菜单快捷方式和常见安装目录查找。桌面端没有带任务启动的接口。",
    },
    "doubao": {
        "label": "豆包工作",
        "commands": ["doubao", "doubao.exe"],
        "shortcut_names": ["豆包工作", "doubao"],
        "exe_names": {"doubao.exe"},
        "docs_mcp": True,
        "docs_context_in_app": True,
        "docs_note": "没找到安装时只说明没找到，不写成已经接入。",
    },
}

_EXE_IN_TEXT = re.compile(
    r"(?:[A-Za-z]:\\(?:[^\\\r\n\x00]+\\)*[^\\\r\n\x00]+\.exe|/(?:[^/\r\n\x00]+/)*[^/\r\n\x00]+\.exe)",
    re.IGNORECASE,
)
_NPM_PREFIX = ""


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


def _split_env_paths(name: str) -> list[Path]:
    raw = os.environ.get(name) or ""
    return [Path(item) for item in raw.split(os.pathsep) if item]


def _shortcut_targets(path: Path) -> list[str]:
    try:
        data = path.read_bytes()
    except OSError:
        return []
    texts = [data.decode("utf-16le", errors="ignore"), data.decode("latin-1", errors="ignore")]
    found = []
    for text in texts:
        for match in _EXE_IN_TEXT.findall(text):
            if match not in found:
                found.append(match)
    return found


def _start_menu_dirs() -> list[Path]:
    custom = _split_env_paths("ELECTRICAL_START_MENU_DIRS")
    if custom:
        return custom
    if os.name != "nt":
        return []
    dirs = []
    appdata = os.environ.get("APPDATA")
    programdata = os.environ.get("PROGRAMDATA")
    if appdata:
        dirs.append(Path(appdata) / "Microsoft" / "Windows" / "Start Menu")
    if programdata:
        dirs.append(Path(programdata) / "Microsoft" / "Windows" / "Start Menu")
    return dirs


def _find_from_shortcuts(needles: list[str]) -> str:
    lowered = [item.lower() for item in needles]
    for root in _start_menu_dirs():
        if not root.exists():
            continue
        for link in root.rglob("*.lnk"):
            name = link.stem.lower()
            if not any(needle in name for needle in lowered):
                continue
            for target in _shortcut_targets(link):
                if Path(target).exists():
                    return target
    return ""


def _install_roots() -> list[Path]:
    custom = _split_env_paths("ELECTRICAL_INSTALL_ROOTS")
    if custom:
        return custom
    if os.name != "nt":
        return []
    roots = []
    for letter in "CDEFGHIJ":
        candidate = Path(f"{letter}:\\workbuddyinternational")
        if candidate.exists():
            roots.append(candidate)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(Path(local))
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        value = os.environ.get(key)
        if value:
            roots.append(Path(value))
    appdata = os.environ.get("APPDATA")
    if appdata:
        roots.append(Path(appdata) / "npm")
    return roots


def _walk_named_exes(root: Path, names: set[str], depth: int, broad: bool) -> list[str]:
    found = []
    if depth < 0 or not root.exists():
        return found
    try:
        children = list(root.iterdir())
    except OSError:
        return found
    for child in children:
        try:
            is_dir = child.is_dir()
        except OSError:
            continue
        if not is_dir and child.name.lower() in names:
            found.append(str(child))
            continue
        if not is_dir or depth == 0:
            continue
        folder = child.name.lower()
        if folder in {"node_modules", ".git", "windows", "winsxs"}:
            continue
        if broad and not any(word in folder for word in ("workbuddy", "doubao", "codex", "npm")):
            continue
        found.extend(_walk_named_exes(child, names, depth - 1, broad))
    return found


def _npmrc_prefix() -> str:
    seen = []
    for path in (agent_home() / ".npmrc", Path.home() / ".npmrc"):
        key = str(path)
        if key in seen or not path.exists():
            continue
        seen.append(key)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            raw = line.strip()
            if not raw or raw.startswith("#") or raw.startswith(";"):
                continue
            if raw.lower().startswith("prefix"):
                _, _, value = raw.partition("=")
                value = value.strip().strip('"').strip("'")
                if value:
                    return value
    return ""


def _npm_prefix() -> str:
    global _NPM_PREFIX
    prefix = os.environ.get("NPM_CONFIG_PREFIX") or os.environ.get("npm_config_prefix") or ""
    if prefix:
        return prefix
    prefix = _npmrc_prefix()
    if prefix:
        return prefix
    if _NPM_PREFIX:
        return _NPM_PREFIX
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if npm:
        try:
            proc = subprocess.run([npm, "prefix", "-g"], capture_output=True, text=True, timeout=5, check=False)
            if proc.returncode == 0:
                prefix = (proc.stdout or "").strip()
        except (OSError, subprocess.TimeoutExpired):
            prefix = ""
    if not prefix and os.name == "nt" and os.environ.get("APPDATA"):
        prefix = str(Path(os.environ["APPDATA"]) / "npm")
    _NPM_PREFIX = prefix
    return prefix


def _prefer_command(paths: list[str]) -> str:
    rank = {".cmd": 0, ".exe": 1, ".ps1": 2, "": 3}
    existing = [item for item in paths if item and Path(item).exists()]
    if not existing:
        return ""
    existing.sort(key=lambda item: rank.get(Path(item).suffix.lower(), 9))
    return existing[0]


def find_agent(agent_id: str) -> str:
    spec = AGENT_SPECS.get(agent_id)
    if not spec:
        return ""
    pinned = os.environ.get(f"ELECTRICAL_AGENT_BIN_{agent_id.upper()}")
    if pinned and Path(pinned).exists():
        return str(Path(pinned))
    found = []
    for name in spec["commands"]:
        path = shutil.which(name)
        if path:
            found.append(path)
    extra = Path.home() / ".local" / "bin"
    for name in spec["commands"]:
        candidate = extra / name
        if candidate.exists():
            found.append(str(candidate))
    shortcut = _find_from_shortcuts(spec["shortcut_names"])
    if shortcut:
        found.append(shortcut)
    names = spec["exe_names"]
    for root in _install_roots():
        broad = root.name.lower() in {"local", "localappdata"} or "program files" in str(root).lower()
        if os.environ.get("LOCALAPPDATA") and root == Path(os.environ["LOCALAPPDATA"]):
            broad = True
        found.extend(_walk_named_exes(root, names, 2 if broad else 4, broad))
    if agent_id == "codex":
        prefix = _npm_prefix()
        if prefix:
            for name in ("codex.cmd", "codex", "codex.ps1", "codex.exe"):
                candidate = Path(prefix) / name
                if candidate.exists():
                    found.append(str(candidate))
    return _prefer_command(found)


def probe_agents() -> list[dict[str, Any]]:
    rows = []
    for key, spec in AGENT_SPECS.items():
        path = find_agent(key)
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


def _command_argv(path: str, args: list[str]) -> list[str]:
    if path.lower().endswith(".py"):
        return [sys.executable, path, *args]
    if path.lower().endswith(".ps1"):
        shell = shutil.which("powershell") or shutil.which("pwsh") or "powershell"
        return [shell, "-NoProfile", "-File", path, *args]
    return [path, *args]


def probe_codex_ready(path: str) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            _command_argv(path, ["mcp", "list"]),
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False, "Codex 没有在时限内回应。"
    except OSError as exc:
        return False, str(exc)
    text = "\n".join(part.strip() for part in (proc.stderr, proc.stdout) if part and part.strip())
    if proc.returncode == 0:
        return True, ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    message = " ".join(lines[:6])[:800] or f"Codex 退出，代码 {proc.returncode}"
    return False, message


def configure_agent(agent_id: str, path: str = "") -> dict[str, Any]:
    result = {
        "configured": False,
        "config_paths": [],
        "remaining_setup": [],
    }
    path = path or find_agent(agent_id)
    mcp_file = _write_mcp_file()
    result["config_paths"].append(str(mcp_file))
    home = agent_home()
    if agent_id == "codex":
        if not path:
            result["remaining_setup"].append("这台电脑上没有找到Codex，还没有接入。")
        return result
    if agent_id == "workbuddy":
        if not path:
            result["remaining_setup"].append("这台电脑上没有找到WorkBuddy，还没有接入。")
            return result
        desktop_cfg = home / ".workbuddy" / "mcp.json"
        _merge_mcp_json(desktop_cfg)
        result["configured"] = True
        result["config_paths"].append(str(desktop_cfg))
        if "codebuddy" in Path(path).name.lower():
            cli_cfg = home / ".codebuddy" / ".mcp.json"
            _merge_mcp_json(cli_cfg)
            result["config_paths"].append(str(cli_cfg))
        result["remaining_setup"].append("WorkBuddy 第一次用时，还要在软件里点一次信任。")
        return result
    if agent_id == "doubao":
        if not path:
            result["remaining_setup"].append("这台电脑上没有找到豆包工作，还没有接入。")
            return result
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
        result["remaining_setup"].append("豆包工作还要在软件里新建连接器，系统不能代填。")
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
        return _command_argv(path, ["exec", "--sandbox", "workspace-write", "--approve-for-me", prompt])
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
    path = find_agent(agent_id)
    override = os.environ.get("ELECTRICAL_AGENT_OVERRIDE_CMD")
    setup = configure_agent(agent_id, path) if not override else {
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
    result["reason"] = f"这台电脑上没有找到{spec['label']}，还没有接入。"
    if not result["remaining_setup"]:
        result["remaining_setup"].append(result["reason"])
    result["fallback"] = "可以改用本系统窗口，或先安装这个软件。"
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
            if proc.returncode not in (0, None):
                launched["task_handed"] = False
                launched["ok"] = False
                launched["reason"] = text[:800] or f"{launched.get('label') or 'Agent'} 没有完成"
                launched["remaining_setup"] = [launched["reason"]]
            record_agent_output(launched, text[-4000:] if text else "")
            after = load_session()
            if after.get("waiting_for_reply") or after.get("status") in ("waiting_user", "done", "idle"):
                return
            if int(after.get("stage") or 0) == stage:
                if proc.returncode in (0, None):
                    record_agent_output(launched, "这一步还没有交回结果。")
                return
    finally:
        with WATCH_LOCK:
            WATCHING = False


def prepare_launch(agent_id: str) -> dict[str, Any]:
    spec = AGENT_SPECS.get(agent_id)
    override = os.environ.get("ELECTRICAL_AGENT_OVERRIDE_CMD")
    if not spec and not override:
        return launch_agent(agent_id, "")
    path = find_agent(agent_id) if spec else ""
    setup = configure_agent(agent_id, path) if spec and not override else {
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
    if agent_id == "codex" and path and not override:
        ready, message = probe_codex_ready(path)
        if not ready:
            result["ok"] = False
            result["task_handed"] = False
            result["reason"] = message
            result["remaining_setup"] = [message]
            return result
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
    result["reason"] = f"这台电脑上没有找到{result['label']}，还没有接入。"
    if not result["remaining_setup"]:
        result["remaining_setup"].append(result["reason"])
    result["fallback"] = "可以改用本系统窗口，或先安装这个软件。"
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
