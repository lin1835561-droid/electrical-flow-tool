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

        self.client.post("/api/agent/submit", json={"findings": [], "complete": True})
        again = self.client.post("/api/agent/attach", json={"agent_name": "workbuddy"})
        self.assertEqual(again.status_code, 200)
        current = again.get_json()
        self.assertEqual(current["stage"], 3)
        self.assertEqual(current["context"]["stage"]["name"], "补齐判断")
        self.assertTrue(current["context"]["handoff"])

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
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "agent_mcp.py")],
            input=json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "stdio", "version": "0"}},
            }) + "\n" + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n",
            cwd=ROOT,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        self.assertEqual(lines[0]["result"]["serverInfo"]["name"], "electrical-flow-tool")
        self.assertTrue(any(item["name"] == "attach" for item in lines[1]["result"]["tools"]))

    def test_local_agent_probe_does_not_claim_unverified_apps(self):
        probed = self.client.get("/api/agent/agents")
        self.assertEqual(probed.status_code, 200)
        agents = {item["id"]: item for item in probed.get_json()["agents"]}
        for key in ("codex", "workbuddy", "doubao"):
            self.assertIn(key, agents)
            self.assertTrue(agents[key]["docs_mcp"])
            self.assertFalse(agents[key]["verified_on_this_machine"])
            self.assertEqual(agents[key]["context_in_app"], "unverified")


if __name__ == "__main__":
    unittest.main()
