"""口述画流程图：规范、备份、排版、增量修改、体检、恢复和 MCP UTF-8。"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

NODES_LIVE = ROOT / "data" / "nodes.json"
PROJECT_LIVE = ROOT / "data" / "project.json"
DEVICES_LIVE = ROOT / "data" / "devices.json"


def _sample_nodes():
    return [
        {
            "node_id": 1,
            "name": "按下启动",
            "type": "step",
            "function": "operator_action",
            "flow": {"on_success_next_step": 2},
        },
        {
            "node_id": 2,
            "name": "同时开始",
            "type": "branch",
            "outcomes": [
                {"condition": "", "target_node": 3, "action_type": "parallel"},
                {"condition": "", "target_node": 4, "action_type": "parallel"},
            ],
        },
        {
            "node_id": 3,
            "name": "取袋气缸下降",
            "type": "step",
            "function": "actuator_output",
            "executors": [{"type": "cylinder", "device_name": "取袋气缸", "control_mode": "单电控"}],
            "detections": [{"type": "磁性开关", "signal_alias": "下降到位"}],
            "flow": {"on_success_next_step": 5},
        },
        {
            "node_id": 4,
            "name": "吸盘吸袋",
            "type": "step",
            "function": "actuator_output",
            "executors": [{"type": "vacuum", "device_name": "取袋吸盘", "spec": {"vacuum_break": True}}],
            "detections": [{"type": "真空检测", "signal_alias": "真空到达"}],
            "flow": {"on_success_next_step": 5},
        },
        {
            "node_id": 5,
            "name": "等齐",
            "type": "merge",
            "flow": {"join_mode": "and", "on_success_next_step": 6},
        },
        {"node_id": 6, "name": "结束", "type": "end", "flow": {}},
    ]


class FlowDrawTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name) / "data"
        self.data_dir.mkdir()
        self.agent_dir = Path(self.tmp.name) / "agent"
        self.agent_dir.mkdir()
        import config
        from core.data_store import save_devices, save_project_file
        from core.node_api import save_nodes

        self._old_data = config.DATA_DIR
        self._old_project = config.PROJECT_JSON
        self._old_agent = os.environ.get("ELECTRICAL_AGENT_DIR")
        config.DATA_DIR = str(self.data_dir)
        config.PROJECT_JSON = str(self.data_dir / "project.json")
        os.environ["ELECTRICAL_AGENT_DIR"] = str(self.agent_dir)
        save_project_file({
            "schema_version": "1.18",
            "project": {"name": "旧项目", "equipment_name": "旧设备"},
            "manual_additions": [],
        })
        save_devices([])
        save_nodes([{
            "node_id": 1,
            "name": "旧步骤",
            "type": "step",
            "function": "other",
            "executors": [],
            "detections": [],
            "flow": {},
            "canvas": {"x": 80, "y": 60},
        }])
        from app import app
        self.client = app.test_client()
        self.live_nodes = NODES_LIVE.read_text(encoding="utf-8") if NODES_LIVE.exists() else ""
        self.live_project = PROJECT_LIVE.read_text(encoding="utf-8") if PROJECT_LIVE.exists() else ""
        self.live_devices = DEVICES_LIVE.read_text(encoding="utf-8") if DEVICES_LIVE.exists() else ""

    def tearDown(self):
        import config
        config.DATA_DIR = self._old_data
        config.PROJECT_JSON = self._old_project
        if self._old_agent is None:
            os.environ.pop("ELECTRICAL_AGENT_DIR", None)
        else:
            os.environ["ELECTRICAL_AGENT_DIR"] = self._old_agent
        if NODES_LIVE.exists():
            self.assertEqual(NODES_LIVE.read_text(encoding="utf-8"), self.live_nodes)
        if PROJECT_LIVE.exists():
            self.assertEqual(PROJECT_LIVE.read_text(encoding="utf-8"), self.live_project)
        if DEVICES_LIVE.exists():
            self.assertEqual(DEVICES_LIVE.read_text(encoding="utf-8"), self.live_devices)
        self.tmp.cleanup()

    def _mcp(self, method, params=None, msg_id=1):
        body = {"jsonrpc": "2.0", "id": msg_id, "method": method}
        if params is not None:
            body["params"] = params
        res = self.client.post("/api/agent/mcp", json=body)
        self.assertEqual(res.status_code, 200, res.get_json())
        return res.get_json()

    def test_http_and_stdio_get_flow_spec(self):
        listed = self._mcp("tools/list", msg_id=2)
        names = [item["name"] for item in listed["result"]["tools"]]
        self.assertIn("get_flow_spec", names)
        self.assertIn("write_flowchart", names)
        self.assertIn("patch_flowchart", names)
        self.assertIn("check_flowchart", names)

        called = self._mcp("tools/call", {"name": "get_flow_spec", "arguments": {}}, 3)
        spec = json.loads(called["result"]["content"][0]["text"])
        self.assertEqual(spec["schema_version"], "1.18")
        self.assertTrue(any("开始画" in rule for rule in spec["hard_rules"]))
        self.assertIn("branch", spec["node_types"])
        self.assertIn("merge", spec["node_types"])
        self.assertIn("alarm_notice", spec["functions"])

        init = self._mcp("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        })
        instructions = init["result"]["instructions"]
        self.assertIn("口述/文字画流程图", instructions)
        self.assertIn("要料清单", instructions)
        self.assertIn("严禁修改画布", instructions)

        env = os.environ.copy()
        env["ELECTRICAL_AGENT_DIR"] = str(self.agent_dir)
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "agent_mcp.py")],
            input=(json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "get_flow_spec", "arguments": {}},
            }, ensure_ascii=False) + "\n").encode("utf-8"),
            cwd=ROOT,
            capture_output=True,
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        line = json.loads(proc.stdout.decode("utf-8").splitlines()[0])
        stdio_spec = json.loads(line["result"]["content"][0]["text"])
        self.assertEqual(stdio_spec["schema_version"], "1.18")

    def test_write_requires_confirm_then_backup_layout(self):
        denied = self.client.post("/api/flow/write", json={"nodes": _sample_nodes(), "confirmed": False})
        self.assertEqual(denied.status_code, 400)
        from core.node_api import load_nodes
        self.assertEqual(load_nodes()[0]["name"], "旧步骤")

        written = self.client.post("/api/flow/write", json={
            "confirmed": True,
            "project": {"name": "取袋示例", "equipment_name": "取袋机", "plc_brand": "欧姆龙"},
            "nodes": _sample_nodes(),
        })
        self.assertEqual(written.status_code, 200, written.get_json())
        body = written.get_json()
        self.assertTrue(body["backup"])
        self.assertEqual(body["node_count"], 6)
        backup_path = self.data_dir / "backups" / body["backup"]
        self.assertTrue(backup_path.is_file())
        snap = json.loads(backup_path.read_text(encoding="utf-8"))
        self.assertEqual(snap["nodes"][0]["name"], "旧步骤")

        from core.flow_layout import nodes_overlap
        nodes = body["project"]["nodes"]
        self.assertFalse(nodes_overlap(nodes))
        by_id = {n["node_id"]: n for n in nodes}
        self.assertEqual(by_id[3]["canvas"]["y"], by_id[4]["canvas"]["y"])
        self.assertNotEqual(by_id[3]["canvas"]["x"], by_id[4]["canvas"]["x"])
        self.assertLess(by_id[1]["canvas"]["y"], by_id[2]["canvas"]["y"])
        self.assertLess(by_id[2]["canvas"]["y"], by_id[3]["canvas"]["y"])
        self.assertEqual(body["project"]["project"]["plc_family"], "欧姆龙")

        rev = self.client.get("/api/canvas/revision").get_json()
        self.assertEqual(rev["writer"], "flow")
        self.assertGreaterEqual(rev["rev"], 1)

    def test_patch_nodes_and_connections(self):
        self.client.post("/api/flow/write", json={"confirmed": True, "nodes": _sample_nodes()})
        patched = self.client.post("/api/flow/patch", json={
            "confirmed": True,
            "update_nodes": [{"node_id": 3, "detections": [{"type": "磁性开关", "signal_alias": "下降到位"}]}],
            "add_nodes": [{
                "node_id": 7,
                "name": "取袋气缸上升",
                "type": "step",
                "function": "actuator_output",
                "executors": [{"type": "cylinder", "device_name": "取袋气缸"}],
                "flow": {"related_action_id": 3, "action_direction": "reverse"},
            }],
            "connections": [{"from": 5, "to": 7, "action_type": "on_success"}, {"from": 7, "to": 6, "action_type": "on_success"}],
            "project": {"plc_family": "三菱"},
        })
        self.assertEqual(patched.status_code, 200, patched.get_json())
        nodes = {n["node_id"]: n for n in patched.get_json()["project"]["nodes"]}
        self.assertIn(7, nodes)
        self.assertEqual(nodes[5]["flow"]["on_success_next_step"], 7)
        self.assertEqual(nodes[7]["flow"]["on_success_next_step"], 6)
        self.assertIsNotNone(nodes[7]["canvas"]["x"])
        self.assertEqual(patched.get_json()["project"]["project"]["plc_family"], "三菱")

        deleted = self.client.post("/api/flow/patch", json={
            "confirmed": True,
            "delete_nodes": [7],
            "connections": [{"from": 5, "to": 6, "action_type": "on_success"}],
        })
        self.assertEqual(deleted.status_code, 200, deleted.get_json())
        ids = [n["node_id"] for n in deleted.get_json()["project"]["nodes"]]
        self.assertNotIn(7, ids)

    def test_check_returns_grouped_pending(self):
        self.client.post("/api/flow/write", json={
            "confirmed": True,
            "project": {"name": "未完成", "equipment_name": "样机"},
            "nodes": [
                {
                    "node_id": 1,
                    "name": "气缸下降",
                    "type": "step",
                    "function": "actuator_output",
                    "executors": [{"type": "cylinder", "device_name": "挡袋气缸"}],
                    "flow": {"on_success_next_step": 2},
                },
                {"node_id": 2, "name": "结束", "type": "end"},
                {"node_id": 9, "name": "孤立加热", "type": "step", "function": "actuator_output",
                 "executors": [{"type": "heater", "device_name": "封口加热"}]},
            ],
        })
        checked = self.client.get("/api/flow/check").get_json()
        rules = [item["rule"] for item in checked["issues"]]
        self.assertIn("isolated", rules)
        categories = [item["category"] for item in checked["pending"]]
        self.assertIn("气缸控制方式", categories)
        self.assertIn("检测开关", categories)
        self.assertIn("加热参数", categories)
        self.assertIn("项目信息", categories)
        questions = " ".join(item["question"] for item in checked["pending"])
        self.assertIn("PLC", questions)

        mcp = self._mcp("tools/call", {"name": "check_flowchart", "arguments": {}}, 4)
        payload = json.loads(mcp["result"]["content"][0]["text"])
        self.assertTrue(payload["pending"])

    def test_backup_restore_and_draw_from_text(self):
        drawn = self.client.post("/api/flow/draw-from-text", json={
            "confirmed": True,
            "text": "按下启动，然后取袋气缸下降，接着吸盘吸袋，最后结束。",
        })
        self.assertEqual(drawn.status_code, 200, drawn.get_json())
        body = drawn.get_json()
        self.assertGreaterEqual(body["node_count"], 4)
        names = [n["name"] for n in body["project"]["nodes"]]
        self.assertIn("吸盘吸袋", names)
        self.assertIn("结束", names)
        self.assertTrue(body["brief"])
        self.assertTrue(any("画了" in line for line in body["brief"]))
        self.assertNotIn("{", "".join(body["brief"]))

        listed = self.client.get("/api/backups").get_json()
        self.assertTrue(listed["backups"])
        restored = self.client.post("/api/backups/restore", json={})
        self.assertEqual(restored.status_code, 200, restored.get_json())
        names = [n["name"] for n in restored.get_json()["project"]["nodes"]]
        self.assertEqual(names, ["旧步骤"])

        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertIn("切回上次自动备份", html)
        self.assertIn("口述画流程图", html)
        self.assertIn("确认开始画", html)
        js = (ROOT / "static" / "js" / "canvas-sync.js").read_text(encoding="utf-8")
        self.assertIn("canvasEditorBusy", js)
        self.assertIn("/api/canvas/revision", js)

    def test_stdio_mcp_utf8_flow_spec_when_windows_stdio_is_gbk(self):
        env = os.environ.copy()
        env.pop("PYTHONUTF8", None)
        env["PYTHONIOENCODING"] = "gbk"
        env["ELECTRICAL_AGENT_DIR"] = str(self.agent_dir)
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
            + json.dumps({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "get_flow_spec", "arguments": {}},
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
        self.assertIn("画流程图", lines[0]["result"]["instructions"])
        spec = json.loads(lines[1]["result"]["content"][0]["text"])
        self.assertIn("报警提示", json.dumps(spec, ensure_ascii=False))
        self.assertTrue(any("打包问" in rule for rule in spec["hard_rules"]))


if __name__ == "__main__":
    unittest.main()
