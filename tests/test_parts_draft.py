"""要料打底、适配器、待判断项、硬校验和 54 步图黄金清单。"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.parts_adapters import parse_markdown, parse_markdown_file
from core.parts_check import check_parts
from core.parts_draft import draft_parts, load_rules
from core.parts_export import draft_to_csv, write_csv
from core.parts_library import load_library
from core.schema import SCHEMA_VERSION, count_linked_executor_io

FIXTURE_LIB = ROOT / "tests" / "fixtures" / "parts_library"
FLOW = ROOT / "tests" / "fixtures" / "flow_54_steps.json"
RULES = load_rules()

GOLD_CODES = [
    "2YQ00200200018",
    "2YQ00100200013",
    "2DQ00500500008",
    "3DL00100100157",
    "2DQ00200200005",
    "2DQ00200100044",
    "2DQ00200700066",
    "2DQ00200400041",
    "2DQ00500400014",
    "2DQ00200400061",
    "2DQ00400100010",
    "2DQ01200900002",
    "2DQ01200900004",
    "2YQ00900600043",
    "2DQ00100100027",
    "2DQ01200100023",
    "2DQ00800100054",
    "2YQ00100300009",
    "2DQ01201100038",
    "2DQ00500200004",
    "2DQ01200400005",
    "2DQ00900100016",
    "2DQ00500300003",
    "2DQ00500300007",
    "2DQ01200200004",
    "2DQ00600100027",
    "2DQ00800200104",
]
GOLD_QTY = {
    "2DQ00200200005": 4,
    "2DQ00200100044": 4,
    "2DQ00800200104": 40,
}
GOLD_EXCLUDED = [
    "气缸 TCL32×100-S、SAU32×570-S，电磁阀（真空阀、通大气阀），伺服驱动器和电机",
    "主气压开关、吸盘负压开关",
    "伺服刹车继电器（2CO）",
    "加料 / 振动控制器",
    "磁性开关安装码",
    "线槽和电缆",
]
RESOLVED = [
    {"kind": "break_only", "node_id": 14, "value": True},
    {"kind": "plc_brand", "value": "欧姆龙"},
]


def _library():
    return load_library(FIXTURE_LIB)


def _flow():
    return json.loads(FLOW.read_text(encoding="utf-8"))


class MarkdownAdapterTest(unittest.TestCase):
    def test_parses_br_spaces_required_and_skips_non_catalog(self):
        library = _library()
        fuse = library.get("2DQ01200900004")
        self.assertIsNotNone(fuse)
        self.assertEqual(fuse.specs.get("额定电流"), "4A")
        self.assertEqual(fuse.specs.get("类型"), "熔断器芯")
        holder = library.get("2DQ01200900002")
        self.assertEqual(holder.specs.get("安装"), "导轨/面板")
        self.assertTrue(any(group.alternative and "2DQ01200900004" in group.codes for group in holder.accessories))

        module = library.get("2DQ00500500008")
        self.assertTrue(any(group.tag == "必选" and "3DL00100100157" in group.codes for group in module.accessories))
        relay = library.get("2DQ00500300003")
        self.assertIn("1CO", relay.model)
        self.assertTrue(any(group.tag == "必选" and "2DQ00500300007" in group.codes for group in relay.accessories))

        sources = {part.source_file for part in library.parts}
        for skipped in ("选型手册.md", "选型参照表.md", "气缸磁性开关对照表.md", "体检报告_20261217.md"):
            self.assertNotIn(skipped, sources)
        self.assertIsNone(library.get("9ZZ99999999999"))
        self.assertEqual(parse_markdown_file(FIXTURE_LIB / "选型手册.md"), [])
        self.assertEqual(parse_markdown("# 空\n\n没有表格\n"), [])


class CsvJsonAdapterTest(unittest.TestCase):
    def test_column_map_draft_and_check(self):
        rules = {
            "role_order": ["widget"],
            "fixed_parts_unused": True,
            "power": {},
            "plc": {"ask_when_missing": False},
            "known_executor_types": [],
            "known_detection_types": [],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = root / "parts.csv"
            csv_path.write_text("PN,NM,MD\nCSV-1,测试件,M-1\n", encoding="utf-8")
            csv_lib = load_library(csv_path, {"code": "PN", "name": "NM", "model": "MD"})
            self.assertEqual(csv_lib.get("CSV-1").name, "测试件")

            json_path = root / "parts.json"
            json_path.write_text(json.dumps({
                "parts": [{
                    "part_code": "JSON-1",
                    "part_name": "JSON件",
                    "part_model": "JM-1",
                    "accessories": [{"code": "JSON-2", "tag": "必选"}],
                }, {
                    "part_code": "JSON-2",
                    "part_name": "配套",
                    "part_model": "JM-2",
                }],
            }, ensure_ascii=False), encoding="utf-8")
            json_lib = load_library(json_path, {"code": "part_code", "name": "part_name", "model": "part_model"})
            self.assertEqual(json_lib.get("JSON-1").model, "JM-1")
            self.assertTrue(any(group.tag == "必选" for group in json_lib.get("JSON-1").accessories))

            draft = draft_parts([], json_lib, rules)
            report = check_parts(draft, json_lib, rules)
            self.assertTrue(report["ok"])
            bad = check_parts({"lines": [{"code": "JSON-1", "qty": 1, "status": "已定"}]}, json_lib, rules)
            self.assertFalse(bad["ok"])
            self.assertTrue(any(item["kind"] == "missing_accessory" for item in bad["errors"]))


class PendingDecisionTest(unittest.TestCase):
    def test_unknown_and_missing_power_do_not_raise(self):
        library = _library()
        flow = [{
            "node_id": 1,
            "name": "安全光幕",
            "type": "step",
            "function": "status_feedback",
            "executors": [],
            "detections": [{"type": "安全光幕", "signal_alias": "光幕", "signal_type": "DI常闭"}],
            "flow": {},
        }, {
            "node_id": 2,
            "name": "输送电机",
            "type": "step",
            "function": "actuator_output",
            "executors": [{"type": "motor", "model": "三相电机", "parameters": {}}],
            "detections": [],
            "flow": {},
        }]
        draft = draft_parts(flow, library, RULES, [{"kind": "plc_brand", "value": "欧姆龙"}])
        kinds = {(item["kind"], item.get("node_id")) for item in draft["pending_decisions"]}
        self.assertIn(("unknown_element", 1), kinds)
        self.assertIn(("missing_power", 2), kinds)
        self.assertTrue(any("安全光幕" in item["reason"] for item in draft["pending_decisions"]))


class HardCheckTest(unittest.TestCase):
    def test_rejects_fake_code_accessory_mechanical_and_qty(self):
        library = _library()
        fake = check_parts({"lines": [{"code": "NOT-A-CODE", "qty": 1}]}, library, RULES)
        self.assertFalse(fake["ok"])
        self.assertTrue(any(item["kind"] == "unknown_code" for item in fake["errors"]))

        relay = check_parts({"lines": [{"code": "2DQ00500300003", "qty": 1}]}, library, RULES)
        self.assertFalse(relay["ok"])
        self.assertTrue(any(item["kind"] == "missing_accessory" for item in relay["errors"]))

        module = check_parts({"lines": [{"code": "2DQ00500500008", "qty": 1}]}, library, RULES)
        self.assertFalse(module["ok"])
        self.assertTrue(any(item.get("accessory") == "3DL00100100157" for item in module["errors"]))

        mechanical = check_parts({"lines": [{"code": "2YQ00100600021", "qty": 1, "name": "主气压开关"}]}, library, RULES)
        # 压力开关可能不在精简库。没有这只编码时，用名称规则直接拦。
        if library.get("2YQ00100600021") is None:
            mechanical = check_parts(
                {"lines": [{"code": "2DQ00200100044", "qty": 1, "name": "主气压开关"}]},
                library,
                RULES,
            )
        self.assertFalse(mechanical["ok"])
        self.assertTrue(any(item["kind"] == "mechanical_in_electrical" for item in mechanical["errors"]))

        bad_qty = check_parts({"lines": [{"code": "2DQ00600100027", "qty": 0}]}, library, RULES)
        self.assertFalse(bad_qty["ok"])
        self.assertTrue(any(item["kind"] == "bad_qty" for item in bad_qty["errors"]))


class GoldFiftyFourTest(unittest.TestCase):
    def test_raw_flow_flags_node_14_and_resolved_matches_gold(self):
        self.assertEqual(SCHEMA_VERSION, "1.18")
        library = _library()
        flow = _flow()
        raw = draft_parts(flow, library, RULES)
        self.assertTrue(any(item.get("node_id") == 14 and item["kind"] == "break_only" for item in raw["pending_decisions"]))
        self.assertEqual(raw["io"]["di"], 16)
        self.assertEqual(raw["io"]["do"], 11)

        draft = draft_parts(flow, library, RULES, RESOLVED)
        self.assertEqual(draft["pending_decisions"], [])
        self.assertEqual(draft["io"]["do"], 10)
        codes = [line["code"] for line in draft["lines"]]
        self.assertEqual(codes, GOLD_CODES)
        qty = {line["code"]: line["qty"] for line in draft["lines"]}
        for code in GOLD_CODES:
            self.assertEqual(qty[code], GOLD_QTY.get(code, 1), code)
        terminal = next(line for line in draft["lines"] if line["code"] == "2DQ00800200104")
        self.assertEqual(terminal["qty"], 40)
        self.assertTrue(terminal["estimate"])
        self.assertEqual(terminal["estimate_mark"], "初估·待画图反推")
        self.assertEqual([item["name"] for item in draft["excluded"]], GOLD_EXCLUDED)
        report = check_parts(draft, library, RULES)
        self.assertEqual(report["errors"], [])
        self.assertTrue(report["ok"])

    def test_heater_units_share_one_detection_di(self):
        nodes = [{
            "node_id": 4,
            "name": "温度到达",
            "type": "step",
            "function": "status_feedback",
            "executors": [],
            "detections": [{
                "type": "温度",
                "signal_alias": "温度",
                "signal_type": "DI常闭",
                "temp_sensor_kind": "K",
                "heater_unit_count": 2,
                "unit_power_w": 600,
            }],
            "flow": {},
        }]
        self.assertEqual(count_linked_executor_io(nodes)["di"], 1)
        draft = draft_parts(nodes, _library(), RULES, [{"kind": "plc_brand", "value": "欧姆龙"}])
        qty = {line["role"]: line["qty"] for line in draft["lines"]}
        self.assertEqual(qty.get("heater_rod"), 2)
        self.assertEqual(qty.get("temp_controller"), 2)
        self.assertEqual(draft["io"]["di"], 1)


class ApiAndCliTest(unittest.TestCase):
    def test_http_and_cli_round_trip_with_bom_csv(self):
        from app import app

        flow = _flow()
        client = app.test_client()
        body = {
            "flow": flow,
            "lib_dir": str(FIXTURE_LIB),
            "resolutions": RESOLVED,
        }
        drafted = client.post("/api/parts/draft", json=body)
        self.assertEqual(drafted.status_code, 200)
        draft = drafted.get_json()
        self.assertEqual([line["code"] for line in draft["lines"]], GOLD_CODES)

        checked = client.post("/api/parts/check", json={
            "draft": draft,
            "lib_dir": str(FIXTURE_LIB),
        })
        self.assertEqual(checked.status_code, 200)
        self.assertTrue(checked.get_json()["ok"])

        exported = client.post("/api/parts/export", json={"draft": draft})
        self.assertEqual(exported.status_code, 200)
        self.assertTrue(exported.data.startswith(b"\xef\xbb\xbf"))
        self.assertIn("2YQ00200200018".encode("utf-8"), exported.data)

        with tempfile.TemporaryDirectory() as tmp:
            flow_path = Path(tmp) / "flow.json"
            res_path = Path(tmp) / "res.json"
            draft_path = Path(tmp) / "draft.json"
            csv_path = Path(tmp) / "out.csv"
            flow_path.write_text(json.dumps(flow, ensure_ascii=False), encoding="utf-8")
            res_path.write_text(json.dumps(RESOLVED, ensure_ascii=False), encoding="utf-8")
            cli = [sys.executable, str(ROOT / "tools" / "parts_list.py"), "--lib", str(FIXTURE_LIB)]
            drafted_cli = subprocess.run(
                cli + ["draft", "--flow", str(flow_path), "--resolutions", str(res_path), "-o", str(draft_path)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(drafted_cli.returncode, 0, drafted_cli.stderr)
            checked_cli = subprocess.run(
                cli + ["check", "--draft", str(draft_path)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(checked_cli.returncode, 0, checked_cli.stdout + checked_cli.stderr)
            exported_cli = subprocess.run(
                cli + ["export", "--draft", str(draft_path), "-o", str(csv_path)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(exported_cli.returncode, 0, exported_cli.stderr)
            raw = csv_path.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            self.assertIn("初估·待画图反推".encode("utf-8"), raw)
            _assert_csv_single_newlines(self, raw)

    def test_csv_newlines_stay_single_under_windows_text_mode(self):
        flow = _flow()
        library = load_library(FIXTURE_LIB)
        draft = draft_parts(flow, library, RULES, RESOLVED)
        csv_text = draft_to_csv(draft)
        self.assertNotIn("\r", csv_text)
        windows_bytes = csv_text.replace("\n", "\r\n").encode("utf-8")
        _assert_csv_single_newlines(self, windows_bytes)
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "parts_list.csv"
            write_csv(csv_path, csv_text)
            raw = csv_path.read_bytes()
            _assert_csv_single_newlines(self, raw)
            self.assertEqual(raw, csv_text.encode("utf-8"))


def _assert_csv_single_newlines(test: unittest.TestCase, raw: bytes) -> None:
    test.assertNotIn(b"\r\r\n", raw)
    test.assertNotIn(b"\r\r", raw)
    text = raw.decode("utf-8-sig")
    rows = [line for line in text.splitlines() if line != ""]
    test.assertGreater(len(rows), 1)
    test.assertEqual(len(text.splitlines()), len(rows))
    test.assertFalse(any(not line.strip() for line in text.splitlines()))


if __name__ == "__main__":
    unittest.main()
