"""v1.17：器件名称；关联气缸步按端计 DI，同一端只计一次。"""

import json
import subprocess
import unittest
from pathlib import Path

from core.node_api import _normalize_node
from core.schema import (
    SCHEMA_VERSION,
    count_linked_executor_io,
    cylinder_end_alias,
    ensure_cylinder_end_detection,
    root_device_name,
    which_cylinder_end,
)

ROOT = Path(__file__).resolve().parents[1]


def _step(node_id, exec_type, **kwargs):
    executor = {
        "type": exec_type,
        "model": kwargs.get("model", ""),
        "device_name": kwargs.get("device_name", ""),
        "control_mode": kwargs.get("control_mode", ""),
        "device_id": kwargs.get("device_id", ""),
        "parameters": {},
    }
    if kwargs.get("spec"):
        executor["spec"] = kwargs["spec"]
    if "device_name" not in kwargs:
        executor.pop("device_name")
    flow = {"related_action_id": kwargs.get("related")}
    if kwargs.get("direction") is not None:
        flow["action_direction"] = kwargs["direction"]
    return {
        "node_id": node_id,
        "name": kwargs.get("name", ""),
        "type": "step",
        "function": kwargs.get("function", "actuator_output"),
        "executors": [executor],
        "detections": kwargs.get("detections", []),
        "flow": flow,
    }


class DeviceNameTest(unittest.TestCase):
    def test_old_executor_stays_blank_and_every_type_keeps_a_filled_name(self):
        self.assertEqual(SCHEMA_VERSION, "1.17")
        old = _normalize_node({
            "node_id": 1,
            "name": "取袋气缸下降到位",
            "type": "step",
            "function": "actuator_output",
            "executors": [{"type": "cylinder", "model": "CDQ2B32-20D"}],
            "detections": [],
            "flow": {},
        })
        self.assertEqual(old["executors"][0]["device_name"], "")
        self.assertEqual(old["executor"]["device_name"], "")
        self.assertNotEqual(old["executors"][0]["device_name"], old["name"])

        custom = _normalize_node({
            "node_id": 2,
            "name": "步骤名不要当器件名",
            "type": "step",
            "executors": [{"type": "custom:ex-3", "device_name": " 取袋吸盘 "}],
            "detections": [],
        })
        self.assertEqual(custom["executors"][0]["device_name"], "取袋吸盘")

        valve = _normalize_node({
            "node_id": 3,
            "name": "松开",
            "type": "step",
            "executors": [{"type": "valve", "model": "SY", "device_name": "取袋吸盘"}],
            "detections": [],
        })
        self.assertEqual(valve["executors"][0]["type"], "valve")
        self.assertEqual(valve["executors"][0]["device_name"], "取袋吸盘")

    def test_alias_prefers_root_device_name_and_does_not_rewrite(self):
        nodes = [
            _step(
                1, "cylinder", name="取袋气缸下降", model="CDQ2B32-20D",
                device_name="取袋气缸下降",
                spec={"end_a_name": "上升", "end_b_name": "下降"},
                detections=[{
                    "type": "磁性开关",
                    "signal_alias": "旧的伸出",
                    "signal_type": "DI常开",
                    "cylinder_end": "extend",
                }],
            ),
            _step(
                2, "cylinder", name="取袋气缸上升", model="CDQ2B32-20D",
                device_name="不要用这一步的",
                related=1, direction="reverse",
            ),
        ]
        self.assertEqual(root_device_name(nodes, nodes[1]), "取袋气缸下降")
        self.assertFalse(ensure_cylinder_end_detection(nodes, 1, "extend"))
        self.assertEqual(nodes[0]["detections"][0]["signal_alias"], "旧的伸出")
        self.assertEqual(len(nodes[0]["detections"]), 1)

        fresh = [_step(
            1, "cylinder", name="取袋气缸下降", model="CDQ2B32-20D",
            device_name="取袋气缸下降",
            spec={"end_a_name": "上升"},
        )]
        self.assertTrue(ensure_cylinder_end_detection(fresh, 1, "extend"))
        self.assertEqual(fresh[0]["detections"][0]["signal_alias"], "取袋气缸上升到位")
        self.assertEqual(
            cylinder_end_alias(nodes[1], nodes[1]["executors"][0], "retract", nodes=nodes),
            "取袋气缸缩回到位",
        )

        library = [_step(
            1, "cylinder", name="下降", model="CDQ2B32-20D", device_id="DV-1",
            spec={"end_a_name": "上升"},
        )]
        devices = [{"device_id": "DV-1", "name": "取袋气缸"}]
        self.assertTrue(ensure_cylinder_end_detection(library, 1, "extend", devices))
        self.assertEqual(library[0]["detections"][0]["signal_alias"], "取袋气缸上升到位")


def _switch(alias):
    return {"type": "磁性开关", "signal_alias": alias, "signal_type": "DI常开"}


class LinkedStoredDetectionTest(unittest.TestCase):
    def test_flow3_keeps_the_retract_sensor_that_exists_only_on_the_linked_step(self):
        raw = json.loads((ROOT / "tests" / "fixtures" / "flow3_v110.json").read_text(encoding="utf-8"))
        nodes = [_normalize_node(node) for node in raw["nodes"]]
        by_id = {node["node_id"]: node for node in nodes}
        step = by_id[32]
        self.assertEqual(step["flow"]["related_action_id"], 16)
        self.assertEqual(step["flow"]["action_direction"], "reverse")
        self.assertEqual(step["detections"][0]["signal_alias"], "移袋气缸缩回到位检测")
        self.assertIsNone(which_cylinder_end(step["detections"][0]))
        self.assertEqual(len(by_id[16]["detections"]), 1)
        self.assertEqual(by_id[16]["detections"][0]["signal_alias"], "移袋气缸伸出到位")
        before = json.loads(json.dumps(step["detections"]))
        counted = count_linked_executor_io(nodes)
        self.assertEqual(step["detections"], before)
        self.assertEqual(counted["di"], 12)
        self.assertEqual(counted["do"], 6)
        self.assertEqual(by_id[10]["detections"][0]["signal_alias"], "取袋气缸上升到位")

        pair = [
            _step(16, "cylinder", name="移袋气缸伸出到位", detections=[_switch("移袋气缸伸出到位")]),
            _step(32, "cylinder", name="移袋气缸缩回到位", related=16, direction="reverse", detections=[
                _switch("移袋气缸缩回到位检测"),
                _switch("另一条缩回到位检测"),
            ]),
        ]
        stored = json.loads(json.dumps(pair[1]["detections"]))
        self.assertEqual(count_linked_executor_io(pair)["di"], 2)
        self.assertEqual(pair[1]["detections"], stored)

        same = [
            _step(16, "cylinder", name="移袋气缸伸出到位", detections=[_switch("移袋气缸伸出到位")]),
            _step(32, "cylinder", name="再伸出", related=16, direction="same", detections=[
                _switch("移袋气缸缩回到位检测"),
            ]),
        ]
        self.assertEqual(count_linked_executor_io(same)["di"], 1)
        self.assertEqual(len(same[1]["detections"]), 1)

    def test_live_duplicate_retract_on_the_linked_step_counts_once(self):
        nodes = [
            _step(16, "cylinder", name="移袋气缸伸出到位", detections=[
                _switch("移袋气缸伸出到位"),
                _switch("移袋气缸缩回到位"),
            ]),
            _step(32, "cylinder", name="移袋气缸缩回到位", related=16, direction="reverse", detections=[
                _switch("移袋气缸缩回到位检测"),
            ]),
        ]
        self.assertIsNone(which_cylinder_end(nodes[1]["detections"][0]))
        stored = json.loads(json.dumps(nodes[1]["detections"]))
        self.assertEqual(count_linked_executor_io(nodes)["di"], 2)
        self.assertEqual(nodes[1]["detections"], stored)

        nodes[1]["flow"]["action_direction"] = "same"
        self.assertEqual(count_linked_executor_io(nodes)["di"], 2)
        self.assertEqual(len(nodes[1]["detections"]), 1)

    def test_reverse_non_cylinder_detection_still_counts(self):
        nodes = [
            _step(1, "vacuum", name="吸住", detections=[{
                "type": "压力",
                "signal_alias": "真空到达",
                "signal_type": "DI常开",
            }]),
            _step(2, "vacuum", name="破真空", related=1, direction="reverse", detections=[{
                "type": "压力",
                "signal_alias": "真空释放",
                "signal_type": "DI常开",
            }]),
        ]
        self.assertEqual(count_linked_executor_io(nodes)["di"], 2)
        self.assertEqual(len(nodes[1]["detections"]), 1)


class JsDeviceNameTest(unittest.TestCase):
    def test_editor_uses_root_name_and_leaves_old_alias(self):
        script = r"""
const fs = require("fs");
const vm = require("vm");
const context = {
  console, setTimeout, clearTimeout,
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
const bare = normalizeExecutorItem({ type: "valve", model: "SY" });
must(bare.device_name === "", "old valve name stays empty");
const named = normalizeExecutorItem({ type: "custom:ex-1", device_name: " 取袋吸盘 " });
must(named.device_name === "取袋吸盘" && named.type === "custom:ex-1", "custom type keeps 器件名称");
nodes = [
  { node_id: 1, name: "取袋气缸下降", type: "step", function: "actuator_output",
    executors: [{ type: "cylinder", model: "CDQ2B32-20D", device_name: "取袋气缸下降",
      spec: { end_a_name: "上升", end_b_name: "下降" } }],
    detections: [{ type: "磁性开关", signal_alias: "旧别名", signal_type: "DI常开", cylinder_end: "extend" }],
    flow: {} },
  { node_id: 2, name: "取袋气缸上升", type: "step", function: "actuator_output",
    executors: [{ type: "cylinder", model: "CDQ2B32-20D", device_name: "不要用这一步的" }],
    detections: [],
    flow: { related_action_id: 1, action_direction: "reverse" } }
];
must(rootDeviceName(nodes[1]) === "取袋气缸下降", "linked step reads the root name");
must(cylinderEndAlias(nodes[0], nodes[0].executors[0], "extend") === "取袋气缸上升到位", "new alias prefers 器件名称");
must(cylinderEndAlias(nodes[1], nodes[1].executors[0], "retract") === "取袋气缸缩回到位", "linked alias does not use the step's own name");
must(toggleCylinderEnd(nodes[0], "extend", true).length === 0, "matching end is not added again");
must(nodes[0].detections[0].signal_alias === "旧别名", "existing alias is not rewritten");
must(SCHEMA_VERSION === "1.17", "editor schema version");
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
