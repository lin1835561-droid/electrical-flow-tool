"""v1.18：步骤号显示；伺服刹车不计点；温度加热套数仍 1 DI；单独破真空阀 1 DO。"""

import json
import subprocess
import unittest
from pathlib import Path

from core.node_api import _normalize_node
from core.schema import (
    SCHEMA_VERSION,
    clean_executor_spec,
    count_executor_io,
    count_linked_executor_io,
    heater_unit_count_of,
    normalize_detection,
    normalize_entry_device,
    unit_power_w_of,
)

ROOT = Path(__file__).resolve().parents[1]


def _step(node_id, exec_type, **kwargs):
    executor = {
        "type": exec_type,
        "model": "",
        "control_mode": "",
        "parameters": {},
    }
    if kwargs.get("spec"):
        executor["spec"] = kwargs["spec"]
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


def _temp(count=None, power=None):
    item = {
        "type": "温度",
        "signal_alias": "温度到达",
        "signal_type": "DI常开",
    }
    if count is not None:
        item["heater_unit_count"] = count
    if power is not None:
        item["unit_power_w"] = power
    return item


class SchemaV118IoTest(unittest.TestCase):
    def test_version(self):
        self.assertEqual(SCHEMA_VERSION, "1.18")

    def test_servo_brake_does_not_add_points_and_false_is_not_stored(self):
        plain = {"type": "servo", "control_mode": "总线"}
        braked = {"type": "servo", "control_mode": "总线", "spec": {"has_brake": True}}
        self.assertEqual(count_executor_io(plain), count_executor_io(braked))
        self.assertEqual(count_executor_io(braked)["do"], 1)
        self.assertEqual(count_executor_io(braked)["di"], 0)
        self.assertIsNone(clean_executor_spec({"has_brake": False}))
        self.assertEqual(clean_executor_spec({"has_brake": True}), {"has_brake": True})

        old = _normalize_node({
            "node_id": 1,
            "name": "送袋",
            "type": "step",
            "function": "actuator_output",
            "executors": [{"type": "servo", "model": ""}],
            "detections": [],
            "flow": {},
        })
        self.assertNotIn("spec", old["executors"][0])

        linked = [
            _step(1, "servo", spec={"has_brake": True}),
            _step(2, "servo", related=1, direction="stop"),
        ]
        bare = [
            _step(1, "servo"),
            _step(2, "servo", related=1, direction="stop"),
        ]
        self.assertEqual(count_linked_executor_io(linked)["do"], 1)
        self.assertEqual(count_linked_executor_io(linked)["devices"], 1)
        self.assertEqual(
            count_linked_executor_io(linked)["do"],
            count_linked_executor_io(bare)["do"],
        )
        self.assertEqual(count_linked_executor_io(linked)["di"], count_linked_executor_io(bare)["di"])

    def test_temperature_units_do_not_multiply_di_and_old_records_stay_bare(self):
        old = normalize_detection({"type": "温度", "signal_alias": "温度到达", "signal_type": "DI常开"})
        self.assertNotIn("heater_unit_count", old)
        self.assertNotIn("unit_power_w", old)
        self.assertEqual(heater_unit_count_of(old), 1)
        self.assertEqual(unit_power_w_of(old), 600)

        kept = normalize_detection(_temp(3, 800))
        self.assertEqual(kept["heater_unit_count"], 3)
        self.assertEqual(kept["unit_power_w"], 800)

        text = normalize_detection(_temp("4", "750.5"))
        self.assertEqual(text["heater_unit_count"], 4)
        self.assertEqual(text["unit_power_w"], 750.5)

        dropped = normalize_detection(_temp(0, -1))
        self.assertNotIn("heater_unit_count", dropped)
        self.assertNotIn("unit_power_w", dropped)
        junk = normalize_detection(_temp("abc", True))
        self.assertNotIn("heater_unit_count", junk)
        self.assertNotIn("unit_power_w", junk)

        other = normalize_detection({
            "type": "光电",
            "signal_alias": "到位",
            "signal_type": "DI常开",
            "heater_unit_count": 4,
            "unit_power_w": 600,
        })
        self.assertNotIn("heater_unit_count", other)
        self.assertNotIn("unit_power_w", other)

        entry = normalize_entry_device(_temp(2, 600))
        self.assertEqual(entry["heater_unit_count"], 2)
        self.assertNotIn("device_id", entry)
        bare_entry = normalize_entry_device({"type": "温度", "signal_alias": "温度到达"})
        self.assertNotIn("heater_unit_count", bare_entry)

        nodes = [{
            "node_id": 7,
            "name": "加热",
            "type": "step",
            "function": "status_feedback",
            "executors": [],
            "detections": [_temp(5, 600)],
            "flow": {},
        }]
        stored = json.loads(json.dumps(nodes[0]["detections"]))
        self.assertEqual(count_linked_executor_io(nodes)["di"], 1)
        self.assertEqual(nodes[0]["detections"], stored)

    def test_vacuum_break_only_is_one_do_and_builtin_break_is_two(self):
        suction = {"type": "vacuum"}
        builtin = {"type": "vacuum", "spec": {"vacuum_break": True}}
        alone = {"type": "vacuum", "spec": {"break_only": True, "vacuum_break": True}}
        alone_bare = {"type": "vacuum", "spec": {"break_only": True}}
        self.assertEqual(count_executor_io(suction)["do"], 1)
        self.assertEqual(count_executor_io(builtin)["do"], 2)
        self.assertEqual(count_executor_io(alone)["do"], 1)
        self.assertEqual(count_executor_io(alone_bare)["do"], 1)
        sensed = {"type": "vacuum", "spec": {"break_only": True, "vacuum_detect": True}}
        self.assertEqual(count_executor_io(sensed), {"di": 1, "do": 1, "hs_di": 0, "hs_do": 0})

        self.assertEqual(
            clean_executor_spec({"vacuum_break_mode": "break_only"}),
            {"break_only": True, "vacuum_break": True},
        )
        self.assertEqual(
            clean_executor_spec({"vacuum_break_mode": "builtin", "break_only": True}),
            {"vacuum_break": True},
        )
        self.assertIsNone(clean_executor_spec({"vacuum_break_mode": ""}))

        two = [
            _step(1, "vacuum"),
            _step(2, "vacuum", spec={"break_only": True}),
        ]
        self.assertEqual(count_linked_executor_io(two)["devices"], 2)
        self.assertEqual(count_linked_executor_io(two)["do"], 2)

        all_break = [
            _step(1, "vacuum", spec={"break_only": True, "vacuum_break": True}),
            _step(2, "vacuum", spec={"break_only": True}, related=1, direction="reverse"),
        ]
        self.assertEqual(count_linked_executor_io(all_break)["devices"], 1)
        self.assertEqual(count_linked_executor_io(all_break)["do"], 1)

        mixed = [
            _step(1, "vacuum"),
            _step(2, "vacuum", spec={"break_only": True, "vacuum_break": True}, related=1, direction="reverse"),
        ]
        self.assertEqual(count_linked_executor_io(mixed)["devices"], 1)
        self.assertEqual(count_linked_executor_io(mixed)["do"], 2)

        stale = [
            _step(1, "vacuum", spec={"break_only": True, "vacuum_break": True}),
            _step(2, "valve", name="通大气阀", related=1, direction="reverse"),
        ]
        self.assertEqual(count_linked_executor_io(stale)["devices"], 1)
        self.assertEqual(count_linked_executor_io(stale)["do"], 1)
        self.assertEqual(stale[1]["executors"][0]["type"], "valve")

        legacy = [
            _step(1, "vacuum", spec={"vacuum_break": True}),
            _step(2, "valve", name="通大气阀", related=1, direction="reverse"),
        ]
        self.assertEqual(count_linked_executor_io(legacy)["do"], 2)
        self.assertEqual(legacy[1]["executors"][0]["type"], "valve")


class JsSchemaV118Test(unittest.TestCase):
    def test_editor_and_canvas_match_python(self):
        script = r"""
const fs = require("fs");
const vm = require("vm");

function must(cond, label) {
  if (!cond) { console.error(label); process.exit(1); }
}

const editorCtx = {
  console, setTimeout, clearTimeout,
  document: {
    readyState: "loading",
    addEventListener() {},
    getElementById() { return null; },
    querySelector() { return null; },
    createElement() { return { style: {}, appendChild() {}, setAttribute() {}, classList: { toggle() {} } }; }
  }
};
editorCtx.must = must;
editorCtx.window = editorCtx;
editorCtx.globalThis = editorCtx;
vm.createContext(editorCtx);
vm.runInContext(fs.readFileSync("static/js/executor-io.js", "utf8"), editorCtx);
vm.runInContext(fs.readFileSync("static/js/editor.js", "utf8") + `
const countExecutorIo = ExecutorIo.countExecutorIo;
const formatIoTally = ExecutorIo.formatIoTally;
must(SCHEMA_VERSION === "1.18", "editor schema");
must(propertyStepHeading({ node_id: 65 }) === "#65", "property heading");
must(propertyStepHeading({}) === "", "empty heading");
must(EXEC_CARD_RULES.servo.spec.join(",") === "has_brake", "servo brake field");
must(EXEC_CARD_RULES.vacuum.spec.join(",") === "vacuum_detect,vacuum_break_mode", "vacuum mode field");

const plain = countExecutorIo({ type: "vacuum" });
const builtin = countExecutorIo({ type: "vacuum", spec: { vacuum_break: true } });
const alone = countExecutorIo({ type: "vacuum", spec: { break_only: true, vacuum_break: true } });
must(plain.do === 1 && builtin.do === 2 && alone.do === 1, "vacuum do");
must(formatIoTally({ type: "vacuum", spec: { break_only: true } }).indexOf("单独的破真空阀占 1 个输出") === 0, "break tally");
must(formatIoTally({ type: "vacuum", spec: { vacuum_break: true } }).indexOf("破真空阀再占 1 个输出") > 0, "builtin tally");
const sensed = countExecutorIo({ type: "vacuum", spec: { break_only: true, vacuum_detect: true } });
must(sensed.di === 1 && sensed.do === 1, "break valve detect");
const servo = countExecutorIo({ type: "servo", control_mode: "总线" });
const braked = countExecutorIo({ type: "servo", control_mode: "总线", spec: { has_brake: true } });
must(servo.do === braked.do && servo.di === braked.di && braked.do === 1, "brake adds no points");

const mode = normalizeExecutorItem({ type: "vacuum", spec: { vacuum_break_mode: "break_only" } });
must(mode.spec.break_only === true && mode.spec.vacuum_break === true && !mode.spec.vacuum_break_mode, "break_only mode");
const cup = normalizeExecutorItem({ type: "vacuum", spec: { vacuum_break_mode: "builtin", break_only: true } });
must(cup.spec.vacuum_break === true && cup.spec.break_only !== true, "builtin mode");
const off = normalizeExecutorItem({ type: "servo", spec: { has_brake: false } });
must(!off.spec, "false brake omitted");

const oldTemp = normalizeDetectionItem({ type: "温度", signal_alias: "温度到达", signal_type: "DI常开" });
must(oldTemp.heater_unit_count === undefined && heaterUnitCountOf(oldTemp) === 1 && unitPowerWOf(oldTemp) === 600, "old temp defaults");
const kept = normalizeDetectionItem({ type: "温度", heater_unit_count: "4", unit_power_w: "750.5" });
must(kept.heater_unit_count === 4 && kept.unit_power_w === 750.5, "temp numbers kept");
const junk = normalizeDetectionItem({ type: "温度", heater_unit_count: 0, unit_power_w: "abc" });
must(junk.heater_unit_count === undefined && junk.unit_power_w === undefined, "invalid temp dropped");
const photo = normalizeDetectionItem({ type: "光电", heater_unit_count: 3, unit_power_w: 600 });
must(photo.heater_unit_count === undefined, "non-temp strips heater fields");
`, editorCtx);

function makeEl(tag) {
  const el = {
    tag: tag,
    attrs: {},
    children: [],
    style: {},
    textContent: "",
    clientWidth: 800,
    clientHeight: 600,
    parentElement: null,
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
    appendChild(child) {
      this.children.push(child);
      child.parentElement = this;
      return child;
    },
    insertBefore(node) {
      this.children.unshift(node);
      node.parentElement = this;
      return node;
    },
    querySelector(sel) {
      const want = String(sel).replace(/^[#.]/, "");
      function walk(node) {
        if (!node || !node.attrs) return null;
        const cls = node.attrs.class || "";
        const id = node.attrs.id || "";
        if (id === want || cls.split(" ").indexOf(want) >= 0) return node;
        const kids = node.children || [];
        for (let i = 0; i < kids.length; i++) {
          const found = walk(kids[i]);
          if (found) return found;
        }
        return null;
      }
      return walk(el);
    }
  };
  Object.defineProperty(el, "firstChild", { get() { return el.children[0] || null; } });
  Object.defineProperty(el, "innerHTML", {
    set() { el.children.length = 0; },
    get() { return ""; }
  });
  return el;
}

const ids = {};
["grid-layer", "connections-layer", "drag-layer", "nodes-layer", "selection-layer", "main-svg"].forEach(function (id) {
  ids[id] = makeEl("g");
  ids[id].attrs.id = id;
});
const svgCtx = {
  console,
  must,
  ids,
  document: {
    createElementNS() { return makeEl("svg"); },
    getElementById(id) { return ids[id] || null; }
  }
};
svgCtx.window = svgCtx;
vm.createContext(svgCtx);
vm.runInContext(fs.readFileSync("static/js/svg-render.js", "utf8") + `
must(NODE_W === 160 && NODE_H === 50, "node box size");
must(stepBadgeText({ node_id: 65 }) === "#65", "badge text");
must(stepBadgeText({}) === "", "empty badge");
const start = connectionStart({ x: 10, y: 20 });
must(start.x === 10 + NODE_W && start.y === 20 + NODE_H / 2, "anchor stays on the box edge");
renderAll([{
  node_id: 65, name: "加热", type: "step", x: 40, y: 80,
  flow: { duration_ms: 1500 }
}], [], null, null);
const badge = ids["nodes-layer"].querySelector(".node-step-no");
must(badge && badge.textContent === "#65", "card shows #65");
const label = ids["nodes-layer"].querySelector(".node-label");
must(label && label.getAttribute("y") === "27", "name moves down when duration is shown");
const shape = ids["nodes-layer"].querySelector(".node-shape");
must(shape.getAttribute("width") === "160" && shape.getAttribute("height") === "50", "shape size");
`, svgCtx);

const html = fs.readFileSync("templates/index.html", "utf8");
must(html.indexOf('id="prop-step-no"') >= 0, "property title hook");
"""
        result = subprocess.run(
            ["node", "-e", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)


class DocsV118Test(unittest.TestCase):
    def test_rule_sources_name_the_new_fields(self):
        schema = (ROOT / "docs" / "SCHEMA.md").read_text(encoding="utf-8")
        phase4 = (ROOT / "docs" / "PHASE4-INTEGRATION.md").read_text(encoding="utf-8")
        for text in (schema, phase4):
            self.assertIn("has_brake", text)
            self.assertIn("heater_unit_count", text)
            self.assertIn("break_only", text)
            self.assertIn("SH420-16", text)
            self.assertTrue("2 个 DO" in text or "2 DO" in text)
            self.assertTrue("1 个 DO" in text or "1 DO" in text)
        self.assertIn("#node_id", schema)
        self.assertIn("v1.18", phase4)
