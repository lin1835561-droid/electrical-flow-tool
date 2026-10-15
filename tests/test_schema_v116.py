"""v1.16：气缸端名称、双电控 DO、变频多段速、加热温度到达、关联步不重复计点。"""

import json
import subprocess
import unittest
from pathlib import Path

from core.node_api import _normalize_node
from core.schema import (
    SCHEMA_VERSION,
    count_executor_io,
    count_linked_executor_io,
    cylinder_end_alias,
    detection_is_cylinder_end,
    ensure_cylinder_end_detection,
    linked_wait_text,
)

ROOT = Path(__file__).resolve().parents[1]


def _step(node_id, exec_type, **kwargs):
    executor = {
        "type": exec_type,
        "model": kwargs.get("model", ""),
        "control_mode": kwargs.get("control_mode", ""),
        "device_id": kwargs.get("device_id", ""),
        "parameters": {},
    }
    if kwargs.get("spec"):
        executor["spec"] = kwargs["spec"]
    flow = {"related_action_id": kwargs.get("related")}
    if kwargs.get("direction") is not None:
        flow["action_direction"] = kwargs["direction"]
    node = {
        "node_id": node_id,
        "name": kwargs.get("name", ""),
        "type": kwargs.get("node_type", "step"),
        "function": kwargs.get("function", "actuator_output"),
        "executors": [] if kwargs.get("no_exec") else [executor],
        "detections": kwargs.get("detections", []),
        "flow": flow,
    }
    return node


class IoRuleTest(unittest.TestCase):
    def test_dual_solenoid_is_two_do_and_valve_stays_one(self):
        single = count_linked_executor_io([
            _step(1, "cylinder", control_mode="单电控", name="下降"),
        ])
        self.assertEqual(single["do"], 1)
        self.assertEqual(single["cylinder_valve_do"], 1)

        blank = count_linked_executor_io([_step(1, "cylinder", name="下降")])
        self.assertEqual(blank["do"], 1)
        self.assertEqual(blank["cylinder_valve_do"], 1)

        dual = count_linked_executor_io([
            _step(1, "cylinder", control_mode="双电控", name="下降"),
            _step(2, "cylinder", control_mode="双电控", related=1, direction="reverse", name="上升"),
        ])
        self.assertEqual(dual["devices"], 1)
        self.assertEqual(dual["do"], 2)
        self.assertEqual(dual["cylinder_valve_do"], 2)

        mixed = count_linked_executor_io([
            _step(1, "cylinder", control_mode="单电控", name="下降"),
            _step(2, "cylinder", control_mode="双电控", related=1, direction="reverse", name="上升"),
        ])
        self.assertEqual(mixed["do"], 2)
        self.assertEqual(mixed["cylinder_valve_do"], 2)

        valve = count_linked_executor_io([
            _step(1, "valve", control_mode="双电控", name="吸"),
        ])
        self.assertEqual(valve["do"], 1)
        self.assertEqual(valve["cylinder_valve_do"], 1)

    def test_vfd_multi_speed_adds_two_do(self):
        self.assertEqual(
            count_executor_io({"type": "vfd", "spec": {"speed_mode": "multi"}}),
            {"di": 0, "do": 3, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "vfd", "spec": {"speed_mode": "multi", "reversible": True}}),
            {"di": 0, "do": 4, "hs_di": 0, "hs_do": 0},
        )
        self.assertEqual(
            count_executor_io({"type": "vfd", "spec": {"speed_mode": "analog"}}),
            {"di": 0, "do": 1, "hs_di": 0, "hs_do": 0},
        )

    def test_heater_temp_reached_and_linked_wait_do_not_double_count(self):
        heater = _step(
            1, "heater", name="封口加热",
            spec={"temp_control": "plc", "temp_reached": True, "power": "2kW"},
        )
        alone = count_linked_executor_io([heater])
        self.assertEqual(alone["di"], 1)
        self.assertEqual(alone["do"], 1)

        meter = count_executor_io({
            "type": "heater",
            "spec": {"temp_control": "meter", "temp_reached": True},
        })
        self.assertEqual(meter, {"di": 1, "do": 0, "hs_di": 0, "hs_do": 0})

        decision = _step(
            2, "heater", name="等温度", node_type="decision", function="status_feedback",
            related=1, no_exec=True,
            detections=[{
                "type": "温度",
                "signal_alias": "温控表温度满足",
                "signal_type": "DI常开",
            }],
        )
        linked = count_linked_executor_io([heater, decision])
        self.assertEqual(linked["di"], 1)
        self.assertEqual(linked["do"], 1)
        self.assertEqual(decision["detections"][0]["signal_alias"], "温控表温度满足")
        self.assertEqual(linked_wait_text([heater, decision], decision), "等待：封口加热温度到达")

        old = _step(
            3, "heater", name="温控表温度满足", function="status_feedback", no_exec=True,
            detections=[{
                "type": "温度",
                "signal_alias": "温度达到",
                "signal_type": "DI常开",
            }],
        )
        self.assertEqual(count_linked_executor_io([old])["di"], 1)
        self.assertEqual(linked_wait_text([old], old), "")
        self.assertEqual(count_linked_executor_io([heater, decision, old])["di"], 2)


class CylinderEndMigrationTest(unittest.TestCase):
    def test_aliases_stay_and_direction_words_match_an_end(self):
        raw = {
            "node_id": 5,
            "name": "取袋气缸下降到位",
            "type": "step",
            "function": "actuator_output",
            "executors": [{
                "type": "cylinder",
                "model": "ABC",
                "control_mode": "单电控",
                "parameters": {},
            }],
            "detections": [{
                "type": "磁性开关",
                "signal_alias": "取袋气缸下降到位",
                "signal_type": "DI常开",
            }],
            "flow": {"related_action_id": None},
        }
        node = _normalize_node(raw)
        self.assertEqual(node["detections"][0]["signal_alias"], "取袋气缸下降到位")
        self.assertNotIn("cylinder_end", node["detections"][0])
        spec = node["executors"][0].get("spec") or {}
        self.assertNotIn("end_a_name", spec)
        self.assertNotIn("end_b_name", spec)
        self.assertTrue(detection_is_cylinder_end(node["detections"][0], "extend"))
        self.assertFalse(detection_is_cylinder_end(node["detections"][0], "retract"))

        up = dict(node["detections"][0])
        up["signal_alias"] = "取袋气缸上升到位"
        self.assertTrue(detection_is_cylinder_end(up, "retract"))

        labels = {"extend": "上升", "retract": "下降"}
        named = {"type": "磁性开关", "signal_alias": "取袋气缸上升到位", "signal_type": "DI常开"}
        self.assertTrue(detection_is_cylinder_end(named, "extend", labels))
        self.assertFalse(detection_is_cylinder_end(named, "retract", labels))
        down = {"type": "磁性开关", "signal_alias": "取袋气缸下降到位", "signal_type": "DI常开"}
        self.assertTrue(detection_is_cylinder_end(down, "retract", labels))

    def test_custom_names_do_not_duplicate_and_linked_step_is_not_double_counted(self):
        nodes = [
            _step(
                1, "cylinder", name="取袋气缸下降", model="ABC", control_mode="单电控",
                spec={"end_a_name": "下降", "end_b_name": "上升"},
                detections=[{
                    "type": "磁性开关",
                    "signal_alias": "取袋气缸下降到位",
                    "signal_type": "DI常开",
                }],
            ),
            _step(
                2, "cylinder", name="取袋气缸上升", model="ABC", control_mode="单电控",
                related=1, direction="reverse",
                spec={"end_a_name": "下降", "end_b_name": "上升"},
                detections=[{
                    "type": "磁性开关",
                    "signal_alias": "取袋气缸上升到位",
                    "signal_type": "DI常开",
                }],
            ),
        ]
        before = [dict(item) for item in nodes[1]["detections"]]
        self.assertFalse(ensure_cylinder_end_detection(nodes, 1, "extend"))
        self.assertFalse(ensure_cylinder_end_detection(nodes, 2, "retract"))
        self.assertEqual(nodes[0]["detections"][0]["signal_alias"], "取袋气缸下降到位")
        self.assertEqual(nodes[1]["detections"], before)
        counted = count_linked_executor_io(nodes)
        self.assertEqual(counted["di"], 2)
        self.assertEqual(counted["do"], 1)
        self.assertEqual(counted["cylinder_valve_do"], 1)

        nodes[1]["detections"].append({
            "type": "磁性开关",
            "signal_alias": "取袋气缸下降到位",
            "signal_type": "DI常开",
        })
        self.assertEqual(count_linked_executor_io(nodes)["di"], 2)
        self.assertEqual(len(nodes[1]["detections"]), 2)

        self.assertEqual(
            linked_wait_text(nodes, nodes[1]),
            "等待：取袋气缸上升到位（来自气缸 ABC）",
        )
        self.assertEqual(linked_wait_text(nodes, nodes[0]), "")

        fresh = [
            _step(1, "cylinder", name="取袋气缸下降", model="CDQ2B32-20D", device_id="DV-1",
                  spec={"end_a_name": "上升"}),
        ]
        devices = [{"device_id": "DV-1", "name": "取袋气缸"}]
        self.assertTrue(ensure_cylinder_end_detection(fresh, 1, "extend", devices))
        self.assertEqual(fresh[0]["detections"][0]["signal_alias"], "取袋气缸上升到位")
        self.assertEqual(
            cylinder_end_alias(fresh[0], fresh[0]["executors"][0], "extend", devices),
            "取袋气缸上升到位",
        )


class Flow3BaselineTest(unittest.TestCase):
    def test_flow3_do_6_and_di_drops_only_the_unmatched_linked_detection(self):
        raw = json.loads((ROOT / "tests" / "fixtures" / "flow3_v110.json").read_text(encoding="utf-8"))
        modes = []
        for node in raw["nodes"]:
            for key in ("executors", "executor"):
                raw_exec = node.get(key)
                items = raw_exec if isinstance(raw_exec, list) else ([raw_exec] if isinstance(raw_exec, dict) else [])
                for item in items:
                    if item.get("type") == "cylinder":
                        modes.append(item.get("control_mode") or "")
        self.assertTrue(modes)
        self.assertNotIn("双电控", modes)
        counted = count_linked_executor_io([_normalize_node(node) for node in raw["nodes"]])
        self.assertEqual(counted["di"], 11)
        self.assertEqual(counted["do"], 6)
        self.assertEqual(SCHEMA_VERSION, "1.17")


class JsV116Test(unittest.TestCase):
    def test_editor_wait_line_pan_and_io(self):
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
must(nextPan(10, 40) === 50, "drag right increases pan");
must(nextPan(-4, -6) === -10, "drag up decreases panY the same way");
const multi = ExecutorIo.countExecutorIo({ type: "vfd", spec: { speed_mode: "multi", reversible: true } });
must(multi.do === 4 && multi.di === 0, "vfd multi adds 2");
const heat = ExecutorIo.countExecutorIo({ type: "heater", spec: { temp_control: "meter", temp_reached: true } });
must(heat.di === 1 && heat.do === 0, "heater temp signal is one DI and meter is zero DO");
const kept = normalizeExecutorItem({ type: "cylinder", model: "ABC", spec: { end_a_name: "上升", end_b_name: "下降" } });
must(kept.spec.end_a_name === "上升" && kept.spec.end_b_name === "下降", "end names round trip");
const bare = normalizeExecutorItem({ type: "cylinder", model: "ABC" });
must(!bare.spec, "missing end names are not invented");
nodes = [
  { node_id: 1, name: "取袋气缸下降", type: "step", function: "actuator_output",
    executors: [{ type: "cylinder", model: "ABC", control_mode: "单电控", spec: { end_a_name: "下降", end_b_name: "上升" } }],
    detections: [{ type: "磁性开关", signal_alias: "取袋气缸下降到位", signal_type: "DI常开" }],
    flow: { related_action_id: null, action_direction: null } },
  { node_id: 2, name: "取袋气缸上升", type: "step", function: "actuator_output",
    executors: [{ type: "cylinder", model: "ABC", control_mode: "单电控", spec: { end_a_name: "下降", end_b_name: "上升" } }],
    detections: [{ type: "磁性开关", signal_alias: "取袋气缸上升到位", signal_type: "DI常开" }],
    flow: { related_action_id: 1, action_direction: "reverse" } }
];
const before = nodes[1].detections.length;
must(toggleCylinderEnd(nodes[1], "retract", true).length === 0, "rising alias is the B end");
must(nodes[1].detections.length === before, "linked detections stay");
const rule = sectionRuleFor(nodes[1]);
must(rule.det === false && rule.exec === false, "linked cylinder hides the detection editor");
must(linkedWaitText(nodes[1]) === "等待：取袋气缸上升到位（来自气缸 ABC）", "wait line uses the stored alias and model");
const heater = { node_id: 8, name: "封口加热", type: "step", function: "actuator_output",
  executors: [{ type: "heater", spec: { temp_control: "plc", temp_reached: true } }],
  detections: [], flow: {} };
const judge = { node_id: 9, name: "到温", type: "decision", function: "status_feedback",
  executors: [], detections: [{ type: "温度", signal_alias: "温控表温度满足", signal_type: "DI常开" }],
  flow: { related_action_id: 8 } };
nodes.push(heater, judge);
must(sectionRuleFor(judge).det === false, "heater wait hides detections");
must(linkedWaitText(judge) === "等待：封口加热温度到达", "heater wait text");
must(judge.detections.length === 1, "heater link does not delete the old detection");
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
