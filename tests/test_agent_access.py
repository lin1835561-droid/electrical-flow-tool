"""要料 Agent 接入：API 上下文、主动接入、环节交接、MCP 和两张流程图。"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.parts_draft import draft_parts, load_rules
from core.parts_library import load_library
from tests.test_parts_draft import FIXTURE_LIB, FLOW, GOLD_CODES, RESOLVED

FLOW3 = ROOT / "tests" / "fixtures" / "flow3_v110.json"
NODES_LIVE = ROOT / "data" / "nodes.json"


class AgentAccessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.agent_dir = Path(self.tmp.name) / "agent"
        self.agent_dir.mkdir()
        self._old_agent = os.environ.get("ELECTRICAL_AGENT_DIR")
        self._old_lib = os.environ.get("ELECTRICAL_PARTS_LIB_DIR")
        os.environ["ELECTRICAL_AGENT_DIR"] = str(self.agent_dir)
        os.environ["ELECTRICAL_PARTS_LIB_DIR"] = str(FIXTURE_LIB)
        from app import app
        self.client = app.test_client()
        self.live_nodes = NODES_LIVE.read_text(encoding="utf-8") if NODES_LIVE.exists() else ""

    def tearDown(self):
        if self._old_agent is None:
            os.environ.pop("ELECTRICAL_AGENT_DIR", None)
        else:
            os.environ["ELECTRICAL_AGENT_DIR"] = self._old_agent
        if self._old_lib is None:
            os.environ.pop("ELECTRICAL_PARTS_LIB_DIR", None)
        else:
            os.environ["ELECTRICAL_PARTS_LIB_DIR"] = self._old_lib
        if NODES_LIVE.exists():
            self.assertEqual(NODES_LIVE.read_text(encoding="utf-8"), self.live_nodes)
        self.tmp.cleanup()

    def _flow54(self):
        return json.loads(FLOW.read_text(encoding="utf-8"))

    def test_api_start_shows_context_and_fifty_four_gold(self):
        started = self.client.post("/api/agent/start", json={
            "lib_dir": str(FIXTURE_LIB),
            "flow": self._flow54(),
            "agent_name": "api",
            "mode": "api",
        })
        self.assertEqual(started.status_code, 200, started.get_json())
        status = started.get_json()
        self.assertEqual(status["stage"], 1)
        self.assertEqual(status["stage_name"], "初看流程图")
        self.assertFalse(status["waiting_for_reply"])

        context = self.client.get("/api/agent/context")
        self.assertEqual(context.status_code, 200)
        body = context.get_json()
        self.assertEqual(body["stage"]["id"], 1)
        self.assertTrue(body["rules"])
        self.assertEqual(body["flow"]["node_count"], 54)
        self.assertGreater(body["library"]["part_count"], 0)
        self.assertIn("catalog", body["library"])

        asked = self.client.post("/api/agent/ask", json={"question": "#14 是否单独破真空？"})
        self.assertEqual(asked.status_code, 200)
        self.assertTrue(asked.get_json()["waiting_for_reply"])
        replied = self.client.post("/api/agent/reply", json={"text": "是单独破真空，PLC 用欧姆龙"})
        self.assertEqual(replied.status_code, 200)
        self.assertFalse(replied.get_json()["waiting_for_reply"])

        stage1 = self.client.post("/api/agent/submit", json={
            "findings": [{"node_id": 14, "issue": "通大气未勾 break_only"}],
            "complete": True,
        })
        self.assertEqual(stage1.status_code, 200, stage1.get_json())
        after_draft = stage1.get_json()
        self.assertEqual(after_draft["stage"], 3)
        self.assertNotEqual(after_draft["conversation_id"], status["conversation_id"])
        handoff = after_draft["handoff"]
        self.assertTrue(handoff.get("findings"))
        self.assertTrue(any(item.get("node_id") == 14 for item in handoff.get("unresolved") or []))
        self.assertNotIn("transcript", handoff)
        self.assertLessEqual(len(json.dumps(handoff, ensure_ascii=False)), 20000)

        context3 = self.client.get("/api/agent/context").get_json()
        self.assertEqual(context3["stage"]["id"], 3)
        self.assertEqual(context3["conversation_id"], after_draft["conversation_id"])
        self.assertTrue(context3["handoff"].get("lines") is not None)

        stage3 = self.client.post("/api/agent/submit", json={
            "resolutions": RESOLVED,
            "complete": True,
        })
        self.assertEqual(stage3.status_code, 200, stage3.get_json())
        after_check = stage3.get_json()
        self.assertEqual(after_check["stage"], 5)
        csv_path = Path(after_check["result_paths"]["csv"])
        self.assertTrue(csv_path.exists())
        raw = csv_path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\r\n", raw)
        self.assertNotIn(b"\r\r", raw)
        csv_text = raw.decode("utf-8-sig")
        self.assertFalse(any(not line.strip() for line in csv_text.splitlines()))

        draft = json.loads(Path(after_check["result_paths"]["draft"]).read_text(encoding="utf-8"))
        self.assertEqual([line["code"] for line in draft["lines"]], GOLD_CODES)
        terminal = next(line for line in draft["lines"] if line["code"] == "2DQ00800200104")
        self.assertEqual(terminal["qty"], 40)
        self.assertEqual(terminal["estimate_mark"], "初估·待画图反推")
        self.assertEqual(len(draft["excluded"]), 6)
        check = json.loads(Path(after_check["result_paths"]["check"]).read_text(encoding="utf-8"))
        self.assertTrue(check["ok"])

        done = self.client.post("/api/agent/submit", json={
            "summary": "清单与点数可交付",
            "system_suggestions": ["流程图应默认提示单独破真空勾选"],
            "complete": True,
        })
        self.assertEqual(done.status_code, 200)
        self.assertEqual(done.get_json()["status"], "done")

        session = self.client.get("/api/agent/session").get_json()
        kinds = {item["kind"] for item in session["transcript"]}
        self.assertTrue({"start", "read", "question", "reply", "output", "script", "handoff"} <= kinds)

    def test_attach_without_ui_start_knows_current_stage(self):
        attached = self.client.post("/api/agent/attach", json={
            "agent_name": "codex",
            "lib_dir": str(FIXTURE_LIB),
            "flow": self._flow54(),
        })
        self.assertEqual(attached.status_code, 200, attached.get_json())
        body = attached.get_json()
        self.assertEqual(body["stage"], 1)
        self.assertEqual(body["context"]["stage"]["id"], 1)
        self.assertEqual(body["context"]["flow"]["node_count"], 54)
        task = body["task"]
        self.assertEqual(task["stage"], 1)
        self.assertTrue(task["rules"])
        self.assertEqual(task["flow"]["node_count"], 54)
        self.assertEqual(task["lib_dir"], str(FIXTURE_LIB))
        self.assertIn("handoff", task)

        self.client.post("/api/agent/submit", json={"findings": [], "complete": True})
        again = self.client.post("/api/agent/attach", json={"agent_name": "workbuddy"})
        self.assertEqual(again.status_code, 200)
        current = again.get_json()
        self.assertEqual(current["stage"], 3)
        self.assertEqual(current["context"]["stage"]["name"], "补齐判断")
        self.assertTrue(current["context"]["handoff"])
        self.assertEqual(current["task"]["stage"], 3)
        self.assertTrue(current["task"]["rules"])
        self.assertTrue(current["task"]["handoff"].get("findings") is not None)

    def test_second_flow_can_draft(self):
        flow3 = json.loads(FLOW3.read_text(encoding="utf-8"))
        started = self.client.post("/api/agent/start", json={
            "lib_dir": str(FIXTURE_LIB),
            "flow": flow3,
            "agent_name": "api",
        })
        self.assertEqual(started.status_code, 200, started.get_json())
        context = self.client.get("/api/agent/context").get_json()
        self.assertEqual(context["flow"]["node_count"], 29)
        self.assertNotEqual(context["flow"]["node_count"], 54)

        self.client.post("/api/agent/submit", json={"findings": [{"note": "另一张图"}], "complete": True})
        session = self.client.get("/api/agent/session").get_json()
        self.assertEqual(session["stage"], 3)
        draft_path = Path(session["result_paths"]["draft"])
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
        library = load_library(FIXTURE_LIB)
        direct = draft_parts(flow3, library, load_rules())
        self.assertEqual(draft["io"], direct["io"])
        self.assertNotEqual(draft["io"].get("di"), 16)

        self.client.post("/api/agent/submit", json={
            "resolutions": [{"kind": "plc_brand", "value": "欧姆龙"}],
            "complete": True,
        })
        session = self.client.get("/api/agent/session").get_json()
        self.assertEqual(session["stage"], 5)
        self.assertTrue(Path(session["result_paths"]["csv"]).exists())

    def test_http_mcp_and_stdio_attach(self):
        init = self.client.post("/api/agent/mcp", json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}},
        })
        self.assertEqual(init.status_code, 200)
        self.assertIn("instructions", init.get_json()["result"])

        listed = self.client.post("/api/agent/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [item["name"] for item in listed.get_json()["result"]["tools"]]
        self.assertIn("attach", names)
        self.assertIn("get_stage_context", names)

        called = self.client.post("/api/agent/mcp", json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "attach", "arguments": {"lib_dir": str(FIXTURE_LIB), "flow": self._flow54()}},
        })
        self.assertEqual(called.status_code, 200)
        text = called.get_json()["result"]["content"][0]["text"]
        payload = json.loads(text)
        self.assertEqual(payload["stage"], 1)
        self.assertEqual(payload["context"]["flow"]["node_count"], 54)

        env = os.environ.copy()
        env.pop("PYTHONUTF8", None)
        env.pop("PYTHONIOENCODING", None)
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "agent_mcp.py")],
            input=(json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "stdio", "version": "0"}},
            }) + "\n" + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n").encode("utf-8"),
            cwd=ROOT,
            capture_output=True,
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        lines = [json.loads(line) for line in proc.stdout.decode("utf-8").splitlines() if line.strip()]
        self.assertEqual(lines[0]["result"]["serverInfo"]["name"], "electrical-flow-tool")
        self.assertTrue(any(item["name"] == "attach" for item in lines[1]["result"]["tools"]))

    def test_stdio_mcp_utf8_when_windows_stdio_is_gbk(self):
        env = os.environ.copy()
        env.pop("PYTHONUTF8", None)
        env["PYTHONIOENCODING"] = "gbk"
        request = (
            json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "中文客户端", "version": "0"},
                },
            }, ensure_ascii=False)
            + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, ensure_ascii=False)
            + "\n"
            + json.dumps({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "attach", "arguments": {"lib_dir": str(FIXTURE_LIB), "flow": self._flow54(), "agent_name": "中文代理"}},
            }, ensure_ascii=False)
            + "\n"
            + json.dumps({
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "search_parts", "arguments": {"query": "热电偶"}},
            }, ensure_ascii=False)
            + "\n"
        )
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "agent_mcp.py")],
            input=request.encode("utf-8"),
            cwd=ROOT,
            capture_output=True,
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        lines = [json.loads(line) for line in proc.stdout.decode("utf-8").splitlines() if line.strip()]
        self.assertIn("电气流程工具", lines[0]["result"]["instructions"])
        descriptions = " ".join(item["description"] for item in lines[1]["result"]["tools"])
        self.assertIn("主动接入要料工作", descriptions)
        attached = json.loads(lines[2]["result"]["content"][0]["text"])
        self.assertEqual(attached["stage"], 1)
        self.assertEqual(attached["context"]["flow"]["node_count"], 54)
        found = json.loads(lines[3]["result"]["content"][0]["text"])
        self.assertEqual(found["query"], "热电偶")
        self.assertTrue(any("热电偶" in (item.get("name") or "") for item in found["hits"]))

        http_search = self.client.post("/api/agent/mcp", json={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "search_parts", "arguments": {"query": "热电偶"}},
        })
        self.assertEqual(http_search.status_code, 200)
        http_found = json.loads(http_search.get_json()["result"]["content"][0]["text"])
        self.assertEqual(http_found["query"], "热电偶")
        self.assertTrue(any("热电偶" in (item.get("name") or "") for item in http_found["hits"]))

    def test_local_agent_probe_does_not_claim_unverified_apps(self):
        probed = self.client.get("/api/agent/agents")
        self.assertEqual(probed.status_code, 200)
        agents = {item["id"]: item for item in probed.get_json()["agents"]}
        for key in ("codex", "workbuddy", "doubao"):
            self.assertIn(key, agents)
            self.assertTrue(agents[key]["docs_mcp"])
            self.assertFalse(agents[key]["verified_on_this_machine"])
            self.assertEqual(agents[key]["context_in_app"], "unverified")

    def test_api_start_exposes_current_task(self):
        started = self.client.post("/api/agent/start", json={
            "lib_dir": str(FIXTURE_LIB),
            "flow": self._flow54(),
            "agent_name": "api",
        })
        self.assertEqual(started.status_code, 200, started.get_json())
        task = started.get_json()["task"]
        self.assertEqual(task["stage_name"], "初看流程图")
        self.assertTrue(task["rules"])
        self.assertEqual(task["flow"]["node_count"], 54)
        self.assertEqual(task["lib_dir"], str(FIXTURE_LIB))
        fetched = self.client.get("/api/agent/task")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.get_json()["stage"], 1)
        session = self.client.get("/api/agent/session").get_json()
        titles = [item["title"] for item in session["transcript"]]
        self.assertIn("当前环节任务", titles)

    def test_local_agent_start_hands_task_and_completes_judgment(self):
        fake = ROOT / "tests" / "fixtures" / "fake_stage_agent.py"
        old = os.environ.get("ELECTRICAL_AGENT_OVERRIDE_CMD")
        os.environ["ELECTRICAL_AGENT_OVERRIDE_CMD"] = str(fake)
        try:
            started = self.client.post("/api/agent/start", json={
                "lib_dir": str(FIXTURE_LIB),
                "flow": self._flow54(),
                "agent_name": "codex",
            })
            self.assertEqual(started.status_code, 200, started.get_json())
            launch = started.get_json()["launch"]
            self.assertTrue(launch.get("task_handed"), launch)
            session = {}
            for _ in range(40):
                session = self.client.get("/api/agent/session").get_json()
                if session.get("status") == "done":
                    break
                import time
                time.sleep(0.15)
            self.assertEqual(session.get("status"), "done", session)
            self.assertEqual(session.get("stage"), 6)
            csv_path = Path(session["result_paths"]["csv"])
            self.assertTrue(csv_path.exists())
            draft = json.loads(Path(session["result_paths"]["draft"]).read_text(encoding="utf-8"))
            self.assertEqual([line["code"] for line in draft["lines"]], GOLD_CODES)
            kinds = {item["kind"] for item in session["transcript"]}
            self.assertTrue({"task", "launch", "output", "script", "handoff"} <= kinds)
            outputs = [item for item in session["transcript"] if item["kind"] == "output"]
            self.assertGreaterEqual(len(outputs), 3)
        finally:
            if old is None:
                os.environ.pop("ELECTRICAL_AGENT_OVERRIDE_CMD", None)
            else:
                os.environ["ELECTRICAL_AGENT_OVERRIDE_CMD"] = old

    def test_window_brief_is_plain_language(self):
        started = self.client.post("/api/agent/start", json={
            "lib_dir": str(FIXTURE_LIB),
            "flow": self._flow54(),
            "agent_name": "api",
        })
        self.assertEqual(started.status_code, 200, started.get_json())
        brief = "\n".join(started.get_json().get("brief") or [])
        self.assertIn("初看流程图", brief)
        self.assertIn("器件库", brief)
        self.assertNotIn('"rules"', brief)
        self.assertNotIn('"node_count"', brief)

    def test_missing_local_agent_keeps_system_window(self):
        started = self.client.post("/api/agent/start", json={
            "lib_dir": str(FIXTURE_LIB),
            "flow": self._flow54(),
            "agent_name": "doubao",
        })
        self.assertEqual(started.status_code, 200, started.get_json())
        body = started.get_json()
        launch = body["launch"]
        self.assertFalse(launch.get("task_handed"))
        self.assertTrue(launch.get("remaining_setup"))
        brief = "\n".join(body.get("brief") or [])
        self.assertIn("没有找到豆包工作", brief)
        self.assertNotIn("已经接入", brief)
        self.assertEqual(body["stage"], 1)
        self.assertEqual(body["task"]["flow"]["node_count"], 54)
        asked = self.client.post("/api/agent/ask", json={"question": "还要等多久？"})
        self.assertTrue(asked.get_json()["waiting_for_reply"])
        replied = self.client.post("/api/agent/reply", json={"text": "先看窗口里的任务"})
        self.assertFalse(replied.get_json()["waiting_for_reply"])
        context = self.client.get("/api/agent/context").get_json()
        self.assertEqual(context["stage"]["id"], 1)
        self.assertTrue(context["rules"])

    def test_workbuddy_mcp_is_not_written_when_program_missing(self):
        home = Path(self.tmp.name) / "home"
        home.mkdir()
        saved = _isolate_agent_probe(self.tmp.name, home)
        try:
            from core.agent_launch import configure_agent, find_agent
            self.assertEqual(find_agent("workbuddy"), "")
            result = configure_agent("workbuddy")
            self.assertFalse((home / ".workbuddy" / "mcp.json").exists())
            self.assertTrue(any("没有找到WorkBuddy" in item for item in result["remaining_setup"]))
            self.assertFalse((ROOT / ".workbuddy" / "mcp.json").exists())
        finally:
            _restore_agent_probe(saved)

    def test_finds_workbuddy_from_shortcut_and_install_folder(self):
        install = Path(self.tmp.name) / "apps" / "WorkBuddyAI"
        install.mkdir(parents=True)
        exe = install / "WorkBuddy.exe"
        exe.write_bytes(b"")
        menu = Path(self.tmp.name) / "startmenu"
        menu.mkdir()
        (menu / "WorkBuddy.lnk").write_bytes(("shortcut " + str(exe)).encode("utf-16le"))
        old_menu = os.environ.get("ELECTRICAL_START_MENU_DIRS")
        old_roots = os.environ.get("ELECTRICAL_INSTALL_ROOTS")
        os.environ["ELECTRICAL_START_MENU_DIRS"] = str(menu)
        os.environ["ELECTRICAL_INSTALL_ROOTS"] = str(Path(self.tmp.name) / "apps")
        try:
            from core.agent_launch import find_agent
            found = find_agent("workbuddy")
            self.assertEqual(Path(found).resolve(), exe.resolve())
        finally:
            if old_menu is None:
                os.environ.pop("ELECTRICAL_START_MENU_DIRS", None)
            else:
                os.environ["ELECTRICAL_START_MENU_DIRS"] = old_menu
            if old_roots is None:
                os.environ.pop("ELECTRICAL_INSTALL_ROOTS", None)
            else:
                os.environ["ELECTRICAL_INSTALL_ROOTS"] = old_roots

    def test_finds_codex_from_npmrc_prefix(self):
        prefix = Path(self.tmp.name) / "npm-from-rc"
        prefix.mkdir()
        (prefix / "codex.cmd").write_text("#!/bin/sh\n", encoding="utf-8")
        home = Path(self.tmp.name) / "home"
        home.mkdir()
        (home / ".npmrc").write_text(f"prefix={prefix}\n", encoding="utf-8")
        saved = _isolate_agent_probe(self.tmp.name, home)
        try:
            from core.agent_launch import find_agent
            found = find_agent("codex")
            self.assertEqual(Path(found).resolve(), (prefix / "codex.cmd").resolve())
        finally:
            _restore_agent_probe(saved)

    def test_finds_codex_from_npm_prefix(self):
        prefix = Path(self.tmp.name) / "npm-global"
        prefix.mkdir()
        cmd = prefix / "codex.cmd"
        cmd.write_text("#!/bin/sh\n", encoding="utf-8")
        old = os.environ.get("NPM_CONFIG_PREFIX")
        os.environ["NPM_CONFIG_PREFIX"] = str(prefix)
        try:
            from core.agent_launch import find_agent
            found = find_agent("codex")
            self.assertEqual(Path(found).name, "codex.cmd")
        finally:
            if old is None:
                os.environ.pop("NPM_CONFIG_PREFIX", None)
            else:
                os.environ["NPM_CONFIG_PREFIX"] = old

    def test_codex_config_error_is_shown_not_only_login(self):
        fake = ROOT / "tests" / "fixtures" / "fake_codex_fail.py"
        home = Path(self.tmp.name) / "home"
        home.mkdir()
        old_bin = os.environ.get("ELECTRICAL_AGENT_BIN_CODEX")
        old_home = os.environ.get("ELECTRICAL_AGENT_HOME")
        os.environ["ELECTRICAL_AGENT_BIN_CODEX"] = str(fake)
        os.environ["ELECTRICAL_AGENT_HOME"] = str(home)
        try:
            started = self.client.post("/api/agent/start", json={
                "lib_dir": str(FIXTURE_LIB),
                "flow": self._flow54(),
                "agent_name": "codex",
            })
            self.assertEqual(started.status_code, 200, started.get_json())
            body = started.get_json()
            launch = body["launch"]
            self.assertFalse(launch.get("task_handed"), launch)
            brief = "\n".join(body.get("brief") or [])
            self.assertIn("unknown variant `audio`", brief)
            self.assertIn("magpie-desktop-models.json", brief)
            self.assertNotIn("尚未登录", brief)
            self.assertFalse((home / ".codex" / "config.toml").exists())
        finally:
            if old_bin is None:
                os.environ.pop("ELECTRICAL_AGENT_BIN_CODEX", None)
            else:
                os.environ["ELECTRICAL_AGENT_BIN_CODEX"] = old_bin
            if old_home is None:
                os.environ.pop("ELECTRICAL_AGENT_HOME", None)
            else:
                os.environ["ELECTRICAL_AGENT_HOME"] = old_home


_PROBE_ENV_KEYS = (
    "PATH",
    "HOME",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "ELECTRICAL_AGENT_HOME",
    "ELECTRICAL_START_MENU_DIRS",
    "ELECTRICAL_INSTALL_ROOTS",
    "ELECTRICAL_AGENT_BIN_CODEX",
    "ELECTRICAL_AGENT_BIN_WORKBUDDY",
    "ELECTRICAL_AGENT_BIN_DOUBAO",
    "NPM_CONFIG_PREFIX",
    "npm_config_prefix",
)


def _isolate_agent_probe(tmp_name: str, home: Path) -> dict:
    saved = {key: os.environ.get(key) for key in _PROBE_ENV_KEYS}
    empty_bin = Path(tmp_name) / "empty-bin"
    empty_menu = Path(tmp_name) / "empty-menu"
    empty_roots = Path(tmp_name) / "empty-roots"
    empty_bin.mkdir(exist_ok=True)
    empty_menu.mkdir(exist_ok=True)
    empty_roots.mkdir(exist_ok=True)
    os.environ["PATH"] = str(empty_bin)
    os.environ["HOME"] = str(home)
    os.environ["USERPROFILE"] = str(home)
    os.environ["ELECTRICAL_AGENT_HOME"] = str(home)
    os.environ["ELECTRICAL_START_MENU_DIRS"] = str(empty_menu)
    os.environ["ELECTRICAL_INSTALL_ROOTS"] = str(empty_roots)
    for key in (
        "HOMEDRIVE",
        "HOMEPATH",
        "ELECTRICAL_AGENT_BIN_CODEX",
        "ELECTRICAL_AGENT_BIN_WORKBUDDY",
        "ELECTRICAL_AGENT_BIN_DOUBAO",
        "NPM_CONFIG_PREFIX",
        "npm_config_prefix",
    ):
        os.environ.pop(key, None)
    from core import agent_launch
    agent_launch._NPM_PREFIX = ""
    return saved


def _restore_agent_probe(saved: dict) -> None:
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    from core import agent_launch
    agent_launch._NPM_PREFIX = ""


if __name__ == "__main__":
    unittest.main()
