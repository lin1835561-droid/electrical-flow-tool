"""v1.14 检测类型：迁移、字段往返、既有点数不漂。"""

import json
import subprocess
import unittest
from pathlib import Path

from core.node_api import _normalize_node
from core.schema import (
    DETECTION_DETAIL_KEYS,
    SCHEMA_VERSION,
    count_linked_executor_io,
)

ROOT = Path(__file__).resolve().parents[1]


def _node(**kwargs):
    base = {
        "node_id": 1,
        "name": "检测",
        "type": "step",
        "function": "status_feedback",
        "executors": [],
        "detections": [],
        "flow": {},
    }
    base.update(kwargs)
    return base


class DetectionMigrationTest(unittest.TestCase):
    def test_sensor_executors_move_and_keep_their_data(self):
        node = _normalize_node(_node(
            function="actuator_output",
            executors=[
                {"type": "cylinder", "model": "CDQ2B32-20D", "control_mode": "双电控"},
                {
                    "type": "温控表",
                    "model": "E5CC-QX2ASM",
                    "signal_alias": "TEMP_OK",
                    "signal_type": "DI常开",
                    "parameters": {"range": "0-200"},
                    "control_mode": "继电器输出",
                },
                {
                    "type": "气压表",
                    "model": "ISE30A",
                    "part_model": "已有型号",
                    "signal_alias": "AIR_OK",
                    "signal_type": "AI模拟量",
                },
                {"type": "光电传感器", "model": "E3Z-D62", "signal_alias": "袋有无"},
                {"type": "indicator", "model": "指示灯"},
                {"type": "emergency_stop", "model": "急停"},
            ],
            detections=[{"type": "磁性开关", "part_model": "SZY5", "signal_alias": "到位", "signal_type": "DI常开"}],
        ))
        exec_types = [item["type"] for item in node["executors"]]
        self.assertEqual(exec_types, ["cylinder", "indicator", "emergency_stop"])
        self.assertEqual(node["executors"][0]["model"], "CDQ2B32-20D")
        self.assertEqual(node["executor"]["type"], "cylinder")

        by_alias = {item["signal_alias"]: item for item in node["detections"]}
        self.assertEqual(set(by_alias), {"到位", "TEMP_OK", "AIR_OK", "袋有无"})

        temp = by_alias["TEMP_OK"]
        self.assertEqual(temp["type"], "温度")
        self.assertEqual(temp["part_model"], "E5CC-QX2ASM")
        self.assertEqual(temp["signal_type"], "DI常开")
        self.assertEqual(temp["legacy_executor"]["parameters"], {"range": "0-200"})
        self.assertEqual(temp["legacy_executor"]["control_mode"], "继电器输出")
        self.assertNotIn("model", temp["legacy_executor"])

        air = by_alias["AIR_OK"]
        self.assertEqual(air["type"], "压力")
        self.assertEqual(air["part_model"], "已有型号")
        self.assertEqual(air["legacy_executor"]["model"], "ISE30A")
        self.assertEqual(air["pressure_form"], "带显示的表")
        self.assertEqual(air["pressure_sign"], "正压")
        self.assertEqual(air["signal_type"], "AI模拟量")

        photo = by_alias["袋有无"]
        self.assertEqual(photo["type"], "光电传感器")
        self.assertEqual(photo["part_model"], "E3Z-D62")
        self.assertNotIn("legacy_executor", photo)

        mag = by_alias["到位"]
        self.assertEqual(mag["type"], "磁性开关")
        self.assertEqual(mag["part_model"], "SZY5")
        self.assertEqual(node["detection"]["signal_alias"], "到位")

    def test_existing_detection_types_map_without_dropping_text(self):
        node = _normalize_node(_node(
            detections=[
                {"type": "压力开关", "part_model": "PS", "signal_alias": "到压", "signal_type": "DI常开", "pressure_form": "开关"},
                {"type": "真空表", "signal_alias": "真空", "signal_type": "DI常开", "measured_object": "吸盘"},
                {"type": "温度传感器", "signal_alias": "料温", "signal_type": "AI模拟量", "temp_sensor_kind": "PT100"},
                {"type": "光电传感器", "signal_alias": "有袋", "signal_type": "DI常开"},
                {"type": "霍尔", "signal_alias": "端", "signal_type": "DI常开", "measured_object": "活塞"},
            ],
            flow={
                "entry_devices": [
                    {"type": "温控表", "part_model": "E5CC", "signal_alias": "TEMP_OK", "signal_type": "DI常开"},
                    {"type": "气压表", "part_model": "ISE30A", "signal_alias": "AIR_OK", "signal_type": "DI常开", "pressure_sign": "负压"},
                ],
                "timeout_ms": 5000,
                "alarm_tag": "留着",
            },
        ))
        kinds = [(item["type"], item["signal_alias"]) for item in node["detections"]]
        self.assertEqual(kinds, [
            ("压力", "到压"),
            ("压力", "真空"),
            ("温度", "料温"),
            ("光电传感器", "有袋"),
            ("霍尔", "端"),
        ])
        pressure, vacuum, temp, photo, hall = node["detections"]
        self.assertEqual(pressure["pressure_form"], "开关")
        self.assertEqual(pressure["part_model"], "PS")
        self.assertEqual(vacuum["pressure_form"], "带显示的表")
        self.assertEqual(vacuum["pressure_sign"], "负压")
        self.assertEqual(vacuum["measured_object"], "吸盘")
        self.assertEqual(temp["temp_sensor_kind"], "PT100")
        self.assertEqual(photo["photo_method"], "")
        self.assertEqual(hall["measured_object"], "活塞")
        self.assertEqual(hall["photo_method"], "")

        entries = node["flow"]["entry_devices"]
        self.assertEqual(entries[0]["type"], "温度")
        self.assertEqual(entries[0]["part_model"], "E5CC")
        self.assertEqual(entries[0]["signal_alias"], "TEMP_OK")
        self.assertNotIn("device_id", entries[0])
        self.assertEqual(entries[1]["type"], "压力")
        self.assertEqual(entries[1]["pressure_sign"], "负压")
        self.assertEqual(entries[1]["pressure_form"], "带显示的表")
        self.assertEqual(node["flow"]["alarm_tag"], "留着")
        self.assertEqual(node["flow"]["timeout_ms"], 5000)

    def test_new_fields_round_trip_and_empty_is_kept(self):
        raw = _node(
            function="status_feedback",
            detections=[{
                "type": "称重",
                "part_model": "",
                "signal_alias": "重量到",
                "signal_type": "AI模拟量",
                "measured_object": "大米",
                "range_text": "0~50kg",
                "sensor_count": "4",
                "weigh_readout": "模块",
                "photo_method": "对射",
                "pulses_per_rev": "",
            }, {
                "type": "编码器",
                "signal_alias": "",
                "signal_type": "",
                "pulses_per_rev": "",
                "measured_object": "",
            }, {
                "type": "料位",
                "level_method": "音叉",
                "measured_object": "颗粒",
                "signal_type": "DI常开",
            }, {
                "type": "接近开关",
                "detect_distance": "4mm",
                "sensor_size": "M12",
                "measured_object": "金属块",
                "signal_type": "DI常开",
            }],
            flow={"entry_devices": [{
                "type": "编码器",
                "pulses_per_rev": "1000",
                "measured_object": "主轴",
                "signal_alias": "Z相",
                "signal_type": "DI脉冲",
            }]},
        )
        once = _normalize_node(raw)
        twice = _normalize_node(once)
        self.assertEqual(twice, once)

        weigh, encoder, level, prox = once["detections"]
        self.assertEqual(weigh["measured_object"], "大米")
        self.assertEqual(weigh["range_text"], "0~50kg")
        self.assertEqual(weigh["sensor_count"], "4")
        self.assertEqual(weigh["weigh_readout"], "模块")
        self.assertEqual(weigh["photo_method"], "")
        self.assertEqual(weigh["pulses_per_rev"], "")
        for key in DETECTION_DETAIL_KEYS:
            self.assertIn(key, encoder)
        self.assertEqual(encoder["type"], "编码器")
        self.assertEqual(encoder["pulses_per_rev"], "")
        self.assertEqual(encoder["measured_object"], "")
        self.assertEqual(level["level_method"], "音叉")
        self.assertEqual(level["range_text"], "")
        self.assertEqual(prox["sensor_size"], "M12")
        self.assertEqual(prox["detect_distance"], "4mm")

        entry = once["flow"]["entry_devices"][0]
        self.assertEqual(entry["type"], "编码器")
        self.assertEqual(entry["pulses_per_rev"], "1000")
        self.assertEqual(entry["measured_object"], "主轴")
        self.assertEqual(entry["signal_type"], "DI脉冲")
        self.assertNotIn("device_id", entry)

        self.assertEqual(SCHEMA_VERSION, "1.18")


class DetectionIoRegressionTest(unittest.TestCase):
    def test_fixtures_keep_the_same_counts(self):
        nodes_path = ROOT / "tests" / "fixtures" / "bag_machine_23.json"
        raw_nodes = json.loads(nodes_path.read_text(encoding="utf-8"))
        normalized = [_normalize_node(node) for node in raw_nodes]
        linked = count_linked_executor_io(normalized)
        self.assertEqual(linked["di"], 6)
        self.assertEqual(linked["cylinder_valve_do"], 3)
        self.assertEqual(linked["do"], 4)

        flow3_path = ROOT / "tests" / "fixtures" / "flow3_v110.json"
        raw_flow3 = json.loads(flow3_path.read_text(encoding="utf-8"))
        self.assertEqual(raw_flow3["schema_version"], "1.10")
        flow3_nodes = [_normalize_node(node) for node in raw_flow3["nodes"]]
        flow3 = count_linked_executor_io(flow3_nodes)
        self.assertEqual(flow3["di"], 12)
        self.assertEqual(flow3["do"], 6)
        # 读入迁移不能改磁盘上的旧文件。
        self.assertEqual(json.loads(nodes_path.read_text(encoding="utf-8")), raw_nodes)
        self.assertEqual(json.loads(flow3_path.read_text(encoding="utf-8"))["schema_version"], "1.10")

    def test_moving_a_sensor_executor_is_not_how_fixtures_are_counted(self):
        # 夹具里没有这种执行器。单独一条误放的光电，迁走以后不再占 DO，改计 DI。
        before = {
            "node_id": 90,
            "name": "袋检测",
            "type": "step",
            "function": "actuator_output",
            "executors": [{"type": "光电传感器", "model": "E3Z"}],
            "detections": [],
        }
        after = _normalize_node(before)
        self.assertEqual(after["executors"], [])
        self.assertEqual(after["detections"][0]["type"], "光电传感器")
        counted = count_linked_executor_io([after])
        self.assertEqual(counted["di"], 1)
        self.assertEqual(counted["do"], 0)


class DetectionEditorParityTest(unittest.TestCase):
    def test_editor_dropdowns_and_round_trip(self):
        script = r"""
const fs = require("fs");
const vm = require("vm");
const context = {
  console,
  setTimeout,
  clearTimeout,
  document: {
    readyState: "loading",
    addEventListener() {},
    getElementById() { return null; },
    querySelector() { return null; },
    createElement() { return { style: {}, appendChild() {}, setAttribute() {}, classList: { toggle() {} } }; }
  }
};
context.window = context;
context.globalThis = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync("static/js/executor-io.js", "utf8"), context);
vm.runInContext(fs.readFileSync("static/js/editor.js", "utf8") + "\nthis.__editorConsts = { EXECUTOR_TYPE_OPTIONS: EXECUTOR_TYPE_OPTIONS, DETECTION_TYPE_OPTIONS: DETECTION_TYPE_OPTIONS, LEGACY_EXECUTOR_LABELS: LEGACY_EXECUTOR_LABELS };\n", context);

function must(cond, label) {
  if (!cond) { console.error(label); process.exit(1); }
}

const execValues = context.__editorConsts.EXECUTOR_TYPE_OPTIONS.map(function (pair) { return pair[0]; });
must(execValues.indexOf("温控表") < 0 && execValues.indexOf("气压表") < 0 && execValues.indexOf("光电传感器") < 0, "executor list drops the three sensors");
must(execValues.indexOf("indicator") < 0 && execValues.indexOf("emergency_stop") < 0 && execValues.indexOf("valve") < 0, "valve, indicator and e-stop leave the dropdown");
must(execValues.indexOf("vacuum") >= 0 && execValues.indexOf("vfd") >= 0 && execValues.indexOf("stepper") >= 0, "new executor types are listed");
must(context.__editorConsts.LEGACY_EXECUTOR_LABELS.indicator === "指示灯" && context.__editorConsts.LEGACY_EXECUTOR_LABELS.valve === "阀", "legacy types still have labels");

const detectValues = context.__editorConsts.DETECTION_TYPE_OPTIONS.map(function (pair) { return pair[0]; });
["磁性开关", "光电传感器", "接近开关", "压力", "温度", "称重", "料位", "编码器"].forEach(function (name) {
  must(detectValues.indexOf(name) >= 0, "missing detection type " + name);
});
must(detectValues.indexOf("压力开关") < 0 && detectValues.indexOf("温度传感器") < 0, "old pressure and temperature labels are migrated, not listed twice");

const loaded = context.normalizeNodeItems({
  node_id: 3,
  type: "step",
  executors: [
    { type: "温控表", model: "E5CC", signal_alias: "TEMP_OK", signal_type: "DI常开", parameters: { a: 1 } },
    { type: "cylinder", model: "CDQ2" }
  ],
  detections: [{ type: "压力开关", signal_alias: "到压", signal_type: "DI常开", part_model: "PS" }]
});
must(loaded.executors.length === 1 && loaded.executors[0].type === "cylinder", "only the cylinder stays an executor");
must(loaded.detections.length === 2, "sensor executor becomes a detection");
const temp = loaded.detections[1];
must(temp.type === "温度" && temp.part_model === "E5CC" && temp.signal_alias === "TEMP_OK", "temperature keeps model and alias");
must(temp.legacy_executor && temp.legacy_executor.parameters.a === 1, "leftover parameters stay");
must(loaded.detections[0].type === "压力" && loaded.detections[0].pressure_form === "开关" && loaded.detections[0].part_model === "PS", "pressure switch maps");

const weigh = context.normalizeDetectionItem({
  type: "称重",
  measured_object: "编织袋",
  range_text: "0~30kg",
  sensor_count: "1",
  weigh_readout: "仪表",
  photo_method: "对射"
});
must(weigh.measured_object === "编织袋" && weigh.range_text === "0~30kg" && weigh.sensor_count === "1" && weigh.weigh_readout === "仪表", "weighing fields round-trip");
must(weigh.photo_method === "" && weigh.pulses_per_rev === "", "other types' fields are emptied");

const blank = context.normalizeDetectionItem({ type: "编码器" });
must(blank.pulses_per_rev === "" && blank.measured_object === "", "empty encoder fields are allowed");

const keys = context.detectionDetailKeys("光电传感器");
must(keys.indexOf("photo_method") >= 0 && keys.indexOf("detect_distance") >= 0 && keys.indexOf("measured_object") >= 0, "photo fields");
must(context.detectionDetailKeys("磁性开关").length === 1, "magnetic switch has only the measured object");
must(context.detectionDetailKeys("接近开关").indexOf("sensor_size") >= 0, "proximity size");
must(context.detectionDetailKeys("料位").indexOf("level_method") >= 0, "level method");

const node = { type: "step", flow: { entry_devices: [{ type: "气压表", part_model: "ISE30A", signal_alias: "AIR", measured_object: "气源" }], alarm_tag: "留着", timeout_ms: 8000 } };
context.ensureFlow(node);
const entry = node.flow.entry_devices[0];
must(entry.type === "压力" && entry.part_model === "ISE30A" && entry.measured_object === "气源", "ensureFlow keeps entry device fields");
must(entry.pressure_form === "带显示的表" && entry.pressure_sign === "正压", "gauge defaults");
must(node.flow.alarm_tag === "留着" && node.flow.timeout_ms === 8000, "ensureFlow does not drop the other flow keys");
must(!Object.prototype.hasOwnProperty.call(entry, "device_id"), "entry device has no device id");
"""
        result = subprocess.run(
            ["node", "-e", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
