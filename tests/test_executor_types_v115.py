"""v1.15 执行器类型、气缸到位去重、自定义类型库。"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.node_api import _clean_executor, _normalize_node  # noqa: E402
from core.schema import (  # noqa: E402
    SCHEMA_VERSION,
    count_executor_io,
    count_linked_executor_io,
    ensure_cylinder_end_detection,
    remove_auto_cylinder_end,
)


def _step(node_id, type_, **kwargs):
    flow = {"related_action_id": kwargs.get("related"), "action_direction": kwargs.get("direction")}
    if "same_position" in kwargs:
        flow["same_position"] = kwargs["same_position"]
    executor = {"type": type_, "model": kwargs.get("model", "")}
    if kwargs.get("spec"):
        executor["spec"] = kwargs["spec"]
    if kwargs.get("io"):
        executor["io_config"] = kwargs["io"]
    if kwargs.get("device_id"):
        executor["device_id"] = kwargs["device_id"]
    if kwargs.get("control_mode"):
        executor["control_mode"] = kwargs["control_mode"]
    return {
        "node_id": node_id,
        "name": kwargs.get("name", "步骤"),
        "type": "step",
        "function": kwargs.get("function", "actuator_output"),
        "executors": [executor],
        "detections": kwargs.get("detections", []),
        "flow": flow,
    }


class NewTypeIoTest(unittest.TestCase):
    def test_version_and_legacy_types_are_not_rewritten(self):
        self.assertEqual(SCHEMA_VERSION, "1.17")
        cleaned = _clean_executor({
            "device_id": "DV-3",
            "type": "valve",
            "model": "SY",
            "control_mode": "单电控",
        })
        self.assertEqual(cleaned["type"], "valve")
        self.assertEqual(cleaned["device_id"], "DV-3")
        self.assertEqual(cleaned["model"], "SY")
        self.assertNotIn("spec", cleaned)
        node = _normalize_node({
            "node_id": 1,
            "name": "灯",
            "type": "step",
            "function": "alarm_output",
            "executors": [{"type": "indicator", "model": "红", "device_id": "DV-8"}],
            "detections": [],
        })
        self.assertEqual(node["executors"][0]["type"], "indicator")
        self.assertEqual(node["executors"][0]["device_id"], "DV-8")

    def test_new_executor_formulas(self):
        self.assertEqual(
            count_executor_io({"type": "vacuum"}),
            {"di": 0, "do": 1, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "vacuum", "spec": {"vacuum_detect": True, "vacuum_break": True}}),
            {"di": 1, "do": 2, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "vfd", "spec": {"speed_mode": "multi", "reversible": True, "fault_signal": True}}),
            {"di": 1, "do": 4, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "vfd", "spec": {"speed_mode": "comm", "reversible": True, "fault_signal": True}}),
            {"di": 1, "do": 0, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "vfd", "spec": {"speed_mode": "analog"}}),
            {"di": 0, "do": 1, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "motor", "spec": {"direction_mode": "single", "thermal_relay": True}}),
            {"di": 1, "do": 1, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "motor", "spec": {"direction_mode": "reversible"}}),
            {"di": 0, "do": 2, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "heater", "spec": {"temp_control": "meter", "power": "2kW"}}),
            {"di": 0, "do": 0, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "heater", "spec": {"temp_control": "plc"}}),
            {"di": 0, "do": 1, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "heater"}),
            {"di": 0, "do": 1, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "stepper", "spec": {"home": True}}),
            {"di": 1, "do": 2, "hs_di": 0, "hs_do": 1},
        )
        self.assertEqual(
            count_executor_io({"type": "vibrator", "spec": {"power": "50W", "speed_adjust": True}}),
            {"di": 0, "do": 1, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "conveyor"}),
            {"di": 0, "do": 0, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "custom:ex-1", "spec": {"custom_di": 2, "custom_do": 0}}),
            {"di": 2, "do": 0, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "custom:ex-2"}),
            {"di": 0, "do": 1, "hs_di": 0, "hs_do": 0},
        )

    def test_actuator_mode_does_not_change_old_files(self):
        legacy = {
            "type": "electric_actuator",
            "io_config": {"hs_di_1": True, "hs_di_2": True, "do_extend": True, "do_retract": True},
        }
        self.assertEqual(count_executor_io(legacy), {"di": 2, "do": 2, "hs_di": 2, "hs_do": 0})
        pulse = {
            "type": "electric_actuator",
            "spec": {"actuator_mode": "pulse", "controller_model": "ABC"},
            "io_config": {"do_pulse": True, "do_direction": True, "do_extend": True, "hs_di_1": True},
        }
        self.assertEqual(count_executor_io(pulse), {"di": 0, "do": 2, "hs_di": 0, "hs_do": 1})
        comm = dict(pulse)
        comm["spec"] = {"actuator_mode": "comm"}
        self.assertEqual(count_executor_io(comm), {"di": 0, "do": 0, "hs_di": 0, "hs_do": 0})

    def test_linked_new_types_count_once_and_plain_types_stay(self):
        vacuum = count_linked_executor_io([
            _step(1, "vacuum", spec={"vacuum_detect": True, "vacuum_break": True}, name="吸住"),
            _step(2, "vacuum", related=1, direction="reverse", spec={"vacuum_break": True}, name="破真空"),
        ])
        self.assertEqual(vacuum["di"], 1)
        self.assertEqual(vacuum["do"], 2)
        self.assertEqual(vacuum["devices"], 1)

        stepper = count_linked_executor_io([
            _step(1, "stepper", spec={"home": True}),
            _step(2, "stepper", related=1, direction="same", same_position=True),
        ])
        self.assertEqual(stepper["di"], 1)
        self.assertEqual(stepper["do"], 2)
        self.assertEqual(stepper["hs_do"], 1)

        parked = count_linked_executor_io([
            _step(1, "stepper", spec={"home": True}, function="other"),
        ])
        self.assertEqual(parked["do"], 0)
        self.assertEqual(parked["di"], 0)

        valve = count_linked_executor_io([
            _step(6, "valve", name="吸住"),
            _step(22, "valve", related=6, direction="reverse", name="松开"),
        ])
        self.assertEqual(valve["do"], 1)
        self.assertEqual(valve["cylinder_valve_do"], 1)

        conveyor = count_linked_executor_io([_step(3, "conveyor")])
        self.assertEqual(conveyor["do"], 1)
        self.assertEqual(conveyor["cylinder_valve_do"], 0)

        custom = count_linked_executor_io([
            _step(1, "custom:ex-9", spec={"custom_di": 2, "custom_do": 0}),
            _step(2, "custom:ex-9", related=1, direction="reverse", spec={"custom_di": 2, "custom_do": 0}),
        ])
        self.assertEqual(custom["di"], 2)
        self.assertEqual(custom["do"], 0)
        self.assertEqual(custom["devices"], 1)


class CylinderEndTest(unittest.TestCase):
    def test_checkbox_does_not_duplicate_or_double_count(self):
        nodes = [
            _step(1, "cylinder", name="取袋气缸下降", model="CDQ2", device_id="DV-1", detections=[{
                "type": "磁性开关",
                "signal_alias": "取袋气缸下降伸出到位",
                "signal_type": "DI常开",
            }]),
            _step(2, "cylinder", name="取袋气缸上升", model="CDQ2", device_id="DV-1", related=1, direction="reverse"),
        ]
        self.assertFalse(ensure_cylinder_end_detection(nodes, 1, "extend"))
        self.assertEqual(len(nodes[0]["detections"]), 1)
        self.assertTrue(ensure_cylinder_end_detection(nodes, 2, "retract"))
        self.assertEqual(nodes[1]["detections"][0]["type"], "磁性开关")
        self.assertEqual(nodes[1]["detections"][0]["signal_alias"], "取袋气缸缩回到位")
        self.assertEqual(nodes[1]["detections"][0]["cylinder_end"], "retract")
        self.assertFalse(ensure_cylinder_end_detection(nodes, 1, "retract"))
        self.assertEqual(len(nodes[1]["detections"]), 1)

        counted = count_linked_executor_io(nodes)
        self.assertEqual(counted["di"], 2)
        self.assertEqual(counted["do"], 1)
        self.assertEqual(counted["cylinder_valve_do"], 1)

        nodes[0]["detections"].append({
            "type": "磁性开关",
            "signal_alias": "再写一条伸出到位",
            "signal_type": "DI常开",
            "cylinder_end": "extend",
        })
        self.assertEqual(count_linked_executor_io(nodes)["di"], 2)
        changed = remove_auto_cylinder_end(nodes, 1, "extend")
        self.assertEqual(changed, [1])
        self.assertEqual(nodes[0]["detections"][0]["signal_alias"], "取袋气缸下降伸出到位")
        self.assertNotIn("cylinder_end", nodes[0]["detections"][0])


class TypeLibraryApiTest(unittest.TestCase):
    def test_round_trip(self):
        import config
        from app import app

        old = config.TYPE_LIBRARY_JSON
        try:
            with tempfile.TemporaryDirectory() as tmp:
                config.TYPE_LIBRARY_JSON = str(Path(tmp) / "type_library.json")
                client = app.test_client()
                created = client.post("/api/type-library/executors", json={
                    "name": "摆动缸",
                    "di": 1,
                    "do": 1,
                    "fields": [
                        {"label": "角度", "kind": "number"},
                        {"label": "安装", "kind": "select", "options": ["法兰", "脚座"]},
                    ],
                })
                self.assertEqual(created.status_code, 201)
                body = created.get_json()
                self.assertEqual(body["id"], "ex-1")
                self.assertEqual(body["di"], 1)
                self.assertEqual(body["fields"][0]["key"], "f1")
                self.assertEqual(body["fields"][1]["options"], ["法兰", "脚座"])

                listed = client.get("/api/type-library").get_json()
                self.assertEqual(listed["executors"][0]["name"], "摆动缸")

                updated = client.put("/api/type-library/executors/ex-1", json={
                    "name": "摆动气缸",
                    "di": 1,
                    "do": 2,
                    "fields": body["fields"],
                })
                self.assertEqual(updated.status_code, 200)
                self.assertEqual(updated.get_json()["do"], 2)

                det = client.post("/api/type-library/detections", json={
                    "name": "色标",
                    "fields": [{"label": "颜色", "kind": "text"}],
                })
                self.assertEqual(det.status_code, 201)
                self.assertEqual(det.get_json()["id"], "det-1")

                empty = client.post("/api/type-library/detections", json={
                    "name": "坏的",
                    "fields": [{"label": "方式", "kind": "select", "options": []}],
                })
                self.assertEqual(empty.status_code, 400)

                self.assertEqual(client.delete("/api/type-library/executors/ex-1").status_code, 200)
                again = client.get("/api/type-library").get_json()
                self.assertEqual(again["executors"], [])
                self.assertEqual(again["detections"][0]["name"], "色标")
                disk = json.loads(Path(config.TYPE_LIBRARY_JSON).read_text(encoding="utf-8"))
                self.assertEqual(disk["detections"][0]["id"], "det-1")
        finally:
            config.TYPE_LIBRARY_JSON = old


class JsCylinderAndPanelTest(unittest.TestCase):
    def test_editor_dedupes_cylinder_ends_and_hides_irrelevant_fields(self):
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
vm.runInContext(fs.readFileSync("static/js/editor.js", "utf8") + `
function must(cond, label) {
  if (!cond) { console.error(label); process.exit(1); }
}
nodes = [
  { node_id: 1, name: "取袋气缸下降", type: "step", function: "actuator_output",
    executors: [{ type: "cylinder", model: "CDQ2", device_id: "DV-9" }],
    detections: [{ type: "磁性开关", signal_alias: "取袋气缸下降伸出到位", signal_type: "DI常开" }],
    flow: {} },
  { node_id: 2, name: "取袋气缸上升", type: "step", function: "actuator_output",
    executors: [{ type: "cylinder", model: "CDQ2", device_id: "DV-9" }],
    detections: [],
    flow: { related_action_id: 1, action_direction: "reverse" } }
];
must(toggleCylinderEnd(nodes[0], "extend", true).length === 0, "manual extend is not duplicated");
must(nodes[0].detections.length === 1, "still one extend detection");
must(toggleCylinderEnd(nodes[0], "retract", true).length === 1, "retract is created");
must(nodes[0].detections[1].cylinder_end === "retract", "auto detection is marked");
must(nodes[0].detections[1].signal_alias === "取袋气缸缩回到位", "prefix drops the direction word");
must(toggleCylinderEnd(nodes[1], "retract", true).length === 0, "linked step does not add another");
const kept = normalizeExecutorItem({ type: "valve", device_id: "DV-3", model: "SY", control_mode: "单电控", spec: { power: "不要丢" } });
must(kept.type === "valve" && kept.device_id === "DV-3" && kept.spec.power === "不要丢", "legacy row keeps device id and hidden spec");
const values = EXECUTOR_TYPE_OPTIONS.map(function (pair) { return pair[0]; });
must(values.indexOf("valve") < 0 && values.indexOf("servo") >= 0 && values.indexOf("vacuum") >= 0, "dropdown list");
must(EXEC_CARD_RULES.servo.model === "驱动器型号" && !EXEC_CARD_RULES.servo.spec, "servo is driver model, no power");
must(EXEC_CARD_RULES.cylinder.ends === true && !EXEC_CARD_RULES.cylinder.io, "cylinder shows end checks, not servo io");
must(EXEC_CARD_RULES.vfd.spec.indexOf("power") >= 0 && !EXEC_CARD_RULES.vfd.model, "vfd hides the generic model");
const endRule = sectionRuleFor({ type: "end", function: "other", executors: [], detections: [], flow: {} });
must(endRule.connect === false, "end hides the connect button");
const stepRule = sectionRuleFor({ type: "step", function: "actuator_output", executors: [{ type: "servo" }], detections: [], flow: {} });
must(stepRule.connect === true && stepRule.motion === true && stepRule.duration === true, "a servo step still shows motion");
const vel = { mode: "velocity", speed: 12, target: 9, unit: "mm", position_ref: "absolute" };
must(normalizeMotion(vel).target === 9, "velocity data keeps the hidden target");
`, context);
"""
        result = subprocess.run(
            ["node", "-e", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
