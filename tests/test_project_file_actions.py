"""新建走 /api/import 先快照再清空；顶栏按钮与保存回退挂在现有打开/另存为流程上。"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class BlankImportTest(unittest.TestCase):
    def test_blank_import_snapshots_then_clears(self):
        import config
        from app import app
        from core.data_store import save_devices, save_project_file
        from core.node_api import save_nodes

        old_data = config.DATA_DIR
        old_project = config.PROJECT_JSON
        try:
            with tempfile.TemporaryDirectory() as tmp:
                config.DATA_DIR = tmp
                config.PROJECT_JSON = str(Path(tmp) / "project.json")
                save_project_file({
                    "schema_version": "1.17",
                    "project": {"name": "旧项目", "equipment_name": "旧设备", "description": "旧描述"},
                    "manual_additions": [{"name": "灯"}],
                })
                save_nodes([{
                    "node_id": 1,
                    "name": "下降",
                    "type": "step",
                    "function": "actuator_output",
                    "executors": [],
                    "detections": [],
                    "flow": {},
                }])
                save_devices([{"device_id": "DV-1", "name": "气缸"}])

                client = app.test_client()
                res = client.post("/api/import", json={
                    "schema_version": "1.17",
                    "project": {},
                    "devices": [],
                    "nodes": [],
                    "manual_additions": [],
                })
                self.assertEqual(res.status_code, 200)
                body = res.get_json()
                self.assertTrue(body["ok"])
                self.assertTrue(body["backup"])
                self.assertEqual(body["imported"], {"nodes": 0, "devices": 0})
                project = body["project"]
                self.assertEqual(project["nodes"], [])
                self.assertEqual(project["devices"], [])
                self.assertEqual(project["project"], {})
                self.assertEqual(project["manual_additions"], [])

                backup_path = Path(tmp) / "backups" / body["backup"]
                self.assertTrue(backup_path.is_file())
                snap = json.loads(backup_path.read_text(encoding="utf-8"))
                self.assertEqual(snap["project"]["name"], "旧项目")
                self.assertEqual(snap["nodes"][0]["name"], "下降")
                self.assertEqual(snap["devices"][0]["device_id"], "DV-1")
                self.assertEqual(snap["manual_additions"][0]["name"], "灯")

                cleared = client.get("/api/project").get_json()
                self.assertEqual(cleared["nodes"], [])
                self.assertEqual(cleared["devices"], [])
                self.assertEqual(cleared["project"], {})
        finally:
            config.DATA_DIR = old_data
            config.PROJECT_JSON = old_project


class HeaderFileActionsTest(unittest.TestCase):
    def test_header_buttons_and_save_fallback(self):
        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "js" / "editor.js").read_text(encoding="utf-8")

        self.assertIn('id="btn-new" onclick="newBlankProject()">新建</button>', html)
        self.assertIn('id="btn-save" onclick="saveOpenedProject()">保存</button>', html)
        self.assertLess(html.index('id="btn-new"'), html.index('id="btn-open"'))
        self.assertLess(html.index('id="btn-open"'), html.index('id="btn-save"'))
        self.assertLess(html.index('id="btn-save"'), html.index('id="btn-export"'))

        self.assertIn("function newBlankProject()", js)
        self.assertIn("function saveOpenedProject()", js)
        self.assertIn("blankProjectPayload()", js)
        self.assertIn('schema_version: SCHEMA_VERSION', js)
        self.assertIn("window.confirm(", js)
        self.assertIn("已取消新建", js)
        self.assertIn("showOpenFilePicker", js)
        self.assertIn("openedFileHandle = null", js)
        save_fn = js.split("async function saveOpenedProject()", 1)[1].split(
            "async function assembleExportPayload()", 1
        )[0]
        self.assertIn("return exportProjectJSON();", save_fn)
        self.assertIn("writeExportToHandle", save_fn)
        self.assertIn("createWritable", save_fn)
        self.assertIn("已取消保存", save_fn)
        self.assertIn("NotAllowedError", save_fn)
        self.assertIn('indexedDB.open("flowtool-fs", 1)', js)
        self.assertIn('idbSet("projectFile"', js)
        self.assertIn("function scheduleFileWriteback()", js)
        self.assertIn("function tryAutoWriteback()", js)
        self.assertIn("await rememberProjectFile(null);", js)
        self.assertIn("scheduleFileWriteback();", js)
