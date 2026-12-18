"""伺服 / 电动推杆勾选加总。

跑法（在仓库根目录）::

    python -m unittest tests.test_executor_io -v
"""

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
    ACTION_DIRECTIONS,
    SCHEMA_VERSION,
    count_executor_io,
    count_linked_executor_io,
    inherits_linked_detection,
    normalize_io_config,
    normalize_motion,
    resolve_detection_ref,
)


def _io(**flags):
    cfg = {"control_bus": flags.pop("control_bus")}
    cfg.update(flags)
    return cfg


class CountExecutorIoTest(unittest.TestCase):
    def test_bus_three_limits_are_3di_0do(self):
        # 原点 + 正向到头 + 反向到头。总线不占输出。
        ex = {
            "type": "servo",
            "control_mode": "总线",
            "io_config": _io(
                control_bus="bus",
                di_home=True,
                di_limit_pos=True,
                di_limit_neg=True,
                do_pulse=True,  # 总线下残留的脉冲勾选不算
            ),
        }
        self.assertEqual(count_executor_io(ex), {"di": 3, "do": 0, "hs_di": 0, "hs_do": 0})

    def test_pulse_example_is_3di_3do_with_one_high_speed_do(self):
        # 2 个极限 + 报警 DI，加上脉冲 / 方向 / 清报警 DO。脉冲 DO 是高速。
        ex = {
            "type": "servo",
            "io_config": _io(
                control_bus="pulse",
                di_limit_pos=True,
                di_limit_neg=True,
                di_alarm=True,
                do_pulse=True,
                do_direction=True,
                do_alarm_reset=True,
            ),
        }
        self.assertEqual(count_executor_io(ex), {"di": 3, "do": 3, "hs_di": 0, "hs_do": 1})

    def test_electric_actuator_two_hall_and_two_do(self):
        ex = {
            "type": "electric_actuator",
            "io_config": _io(
                control_bus="",
                hs_di_1=True,
                hs_di_2=True,
                do_extend=True,
                do_retract=True,
            ),
        }
        self.assertEqual(count_executor_io(ex), {"di": 2, "do": 2, "hs_di": 2, "hs_do": 0})

    def test_legacy_pulse_string_without_io_config_stays_one_high_speed_do(self):
        ex = {"type": "servo", "control_mode": "脉冲控制", "parameters": {}}
        self.assertEqual(count_executor_io(ex), {"di": 0, "do": 1, "hs_di": 0, "hs_do": 1})

    def test_explicit_pulse_with_nothing_checked_is_zero(self):
        ex = {"type": "servo", "control_mode": "脉冲控制", "io_config": {"control_bus": "pulse"}}
        self.assertEqual(count_executor_io(ex), {"di": 0, "do": 0, "hs_di": 0, "hs_do": 0})

    def test_unconfigured_servo_keeps_one_plain_do(self):
        ex = {"type": "servo", "control_mode": ""}
        self.assertEqual(count_executor_io(ex), {"di": 0, "do": 1, "hs_di": 0, "hs_do": 0})

    def test_cylinder_is_not_counted_here(self):
        ex = {"type": "cylinder", "control_mode": "单电控"}
        self.assertEqual(count_executor_io(ex), {"di": 0, "do": 0, "hs_di": 0, "hs_do": 0})


class IoConfigRoundTripTest(unittest.TestCase):
    def test_empty_io_config_is_dropped(self):
        cleaned = _clean_executor({
            "type": "servo",
            "control_mode": "脉冲控制",
            "io_config": {},
        })
        self.assertNotIn("io_config", cleaned)
        self.assertEqual(cleaned["control_mode"], "脉冲控制")
        self.assertIsNone(normalize_io_config({}))

    def test_explicit_config_keeps_every_bool(self):
        cleaned = _clean_executor({
            "type": "servo",
            "control_mode": "脉冲控制",
            "io_config": {
                "control_bus": "pulse",
                "di_limit_pos": True,
                "di_limit_neg": True,
                "di_alarm": True,
                "do_pulse": True,
                "do_direction": True,
                "do_alarm_reset": True,
            },
        })
        self.assertEqual(cleaned["io_config"]["control_bus"], "pulse")
        self.assertTrue(cleaned["io_config"]["do_pulse"])
        self.assertFalse(cleaned["io_config"]["di_home"])
        self.assertEqual(
            count_executor_io(cleaned),
            {"di": 3, "do": 3, "hs_di": 0, "hs_do": 1},
        )

    def test_missing_key_is_not_invented(self):
        cleaned = _clean_executor({"type": "servo", "control_mode": "脉冲控制"})
        self.assertNotIn("io_config", cleaned)


class BagMachineReadableTest(unittest.TestCase):
    def test_twenty_three_nodes_and_legacy_servo_unchanged(self):
        path = ROOT / "tests" / "fixtures" / "bag_machine_23.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(raw), 23)

        n14 = next(node for node in raw if node["node_id"] == 14)
        self.assertEqual(n14["flow"]["on_fail_action"], "rollback")

        normalized = [_normalize_node(node) for node in raw]
        self.assertEqual(len(normalized), 23)
        servo_nodes = [
            node for node in normalized
            if any(item.get("type") == "servo" for item in node["executors"])
        ]
        self.assertEqual(len(servo_nodes), 1)
        executor = servo_nodes[0]["executors"][0]
        self.assertEqual(servo_nodes[0]["name"], "伺服输送送袋子")
        self.assertEqual(executor["control_mode"], "脉冲控制")
        self.assertNotIn("io_config", executor)
        self.assertEqual(executor, servo_nodes[0]["executor"])
        self.assertEqual(
            count_executor_io(executor),
            {"di": 0, "do": 1, "hs_di": 0, "hs_do": 1},
        )
        self.assertEqual(SCHEMA_VERSION, "1.18")
        self.assertIsNone(executor.get("motion"))
        raw_text = (ROOT / "tests" / "fixtures" / "bag_machine_23.json").read_text(encoding="utf-8")
        self.assertNotIn("duration_ms", raw_text)
        self.assertNotIn("motion", raw_text)
        self.assertTrue(all(node["flow"].get("duration_ms") is None for node in normalized))

        # 气缸/阀按连通分量：N5/N10/N18 一台，N6/N22 一台，N16 一台。两两配对会得到 4 个 DO。
        # v1.9 方向：#10 上升 = 反方向；#18 再次下降 = 同方向（沿用 #5，自己没有检测）；
        # #22 松开袋子相对 #6 吸住 = 反方向。这三步 detections 都是空的，所以 DI 仍是 6。
        by_id = {node["node_id"]: node for node in normalized}
        raw_merge = next(node for node in raw if node["node_id"] == 3)
        self.assertEqual(raw_merge["type"], "merge")
        self.assertNotIn("join_mode", raw_merge["flow"])
        self.assertEqual(by_id[3]["flow"]["join_mode"], "and")
        self.assertEqual(by_id[3]["flow"]["on_success_next_step"], 4)
        self.assertEqual(by_id[10]["flow"]["action_direction"], "reverse")
        self.assertIsNone(by_id[10]["flow"]["same_position"])
        self.assertEqual(by_id[10]["executors"][0]["type"], "cylinder")
        self.assertEqual(by_id[18]["flow"]["action_direction"], "same")
        self.assertIsNone(by_id[18]["flow"]["same_position"])
        self.assertEqual(by_id[18]["detections"], [])
        self.assertEqual(by_id[18]["executors"][0]["type"], "cylinder")
        self.assertTrue(inherits_linked_detection(by_id[18]))
        self.assertFalse(inherits_linked_detection(by_id[10]))
        self.assertEqual(by_id[22]["flow"]["action_direction"], "reverse")
        self.assertEqual(by_id[22]["executors"][0]["type"], "valve")
        self.assertFalse(inherits_linked_detection(by_id[22]))
        self.assertEqual(by_id[5]["detections"][0]["signal_alias"], "取袋气缸下降到位")
        linked = count_linked_executor_io(normalized)
        self.assertEqual(linked["di"], 6)
        self.assertEqual(linked["cylinder_valve_do"], 3)
        self.assertEqual(linked["devices"], 4)
        self.assertEqual(linked["do"], 4)
        self.assertEqual(linked["hs_di"], 0)
        self.assertEqual(linked["hs_do"], 1)


def _step(node_id, exec_type, related=None, io=None, function="actuator_output", control_mode="", detections=None, name="", direction=None, same_position=None, motion=None):
    executor = {"type": exec_type, "control_mode": control_mode, "parameters": {}}
    if io is not None:
        executor["io_config"] = io
    if motion is not None:
        executor["motion"] = motion
    flow = {"related_action_id": related}
    if direction is not None:
        flow["action_direction"] = direction
    if same_position is not None:
        flow["same_position"] = same_position
    return {
        "node_id": node_id,
        "name": name,
        "type": "step",
        "function": function,
        "executors": [executor],
        "detections": detections or [],
        "flow": flow,
    }


def _det(alias):
    return {"type": "磁性开关", "signal_type": "DI常开", "signal_alias": alias}


_PULSE_FULL = _io(
    control_bus="pulse",
    di_limit_pos=True,
    di_limit_neg=True,
    di_alarm=True,
    do_pulse=True,
    do_direction=True,
    do_alarm_reset=True,
)

_PUSHROD_FULL = _io(
    control_bus="",
    hs_di_1=True,
    hs_di_2=True,
    do_extend=True,
    do_retract=True,
)


class LinkedExecutorIoTest(unittest.TestCase):
    def test_two_full_pulse_servos_linked_are_one_device(self):
        # 送袋 + 回接袋位都勾满。不关联会是 6 DI / 6 DO。
        nodes = [
            _step(1, "servo", io=_PULSE_FULL, name="送袋"),
            _step(2, "servo", related=1, io=_PULSE_FULL, name="回接袋位"),
        ]
        self.assertEqual(
            count_linked_executor_io(nodes),
            {"devices": 1, "di": 3, "do": 3, "hs_di": 0, "hs_do": 1, "cylinder_valve_do": 0},
        )

    def test_checked_points_are_a_union(self):
        # 送袋勾了报警，回位没勾；回位多勾了清报警。两边都没有的点不能凭空出现。
        # 三步串成一条链（第三步指回第二步），仍是一台，不是两两配对。
        nodes = [
            _step(1, "servo", name="送袋", io=_io(
                control_bus="pulse",
                di_limit_pos=True,
                di_alarm=True,
                do_pulse=True,
            )),
            _step(2, "servo", related=1, name="回接袋位", io=_io(
                control_bus="pulse",
                di_limit_neg=True,
                do_direction=True,
            )),
            _step(3, "servo", related=2, name="再送一截", io=_io(
                control_bus="pulse",
                do_alarm_reset=True,
            )),
        ]
        self.assertEqual(
            count_linked_executor_io(nodes),
            {"devices": 1, "di": 3, "do": 3, "hs_di": 0, "hs_do": 1, "cylinder_valve_do": 0},
        )

    def test_two_pushrods_linked_count_once(self):
        nodes = [
            _step(1, "electric_actuator", name="推出", io=_PUSHROD_FULL),
            _step(2, "electric_actuator", related=1, name="收回", io=_io(
                control_bus="",
                hs_di_1=True,
                do_extend=True,
            )),
        ]
        self.assertEqual(
            count_linked_executor_io(nodes),
            {"devices": 1, "di": 2, "do": 2, "hs_di": 2, "hs_do": 0, "cylinder_valve_do": 0},
        )

    def test_unlinked_servos_stay_two_devices(self):
        nodes = [
            _step(1, "servo", io=_PULSE_FULL, name="送袋"),
            _step(2, "servo", io=_PULSE_FULL, name="另一台伺服"),
        ]
        self.assertEqual(
            count_linked_executor_io(nodes),
            {"devices": 2, "di": 6, "do": 6, "hs_di": 0, "hs_do": 2, "cylinder_valve_do": 0},
        )

    def test_new_executor_type_linked_is_one_plain_do(self):
        # 没进勾选名单的类型不用改计数函数：关联后一台、1 个输出。
        nodes = [
            _step(1, "conveyor", name="正转"),
            _step(2, "conveyor", related=1, name="反转"),
        ]
        got = count_linked_executor_io(nodes)
        self.assertEqual(got["devices"], 1)
        self.assertEqual(got["do"], 1)
        self.assertEqual(got["di"], 0)
        self.assertEqual(got["cylinder_valve_do"], 0)

    def test_cylinder_chain_and_valve_pair_stay_one_do_each(self):
        nodes = [
            _step(5, "cylinder", name="下降", detections=[{
                "type": "磁性开关", "signal_type": "DI常开", "signal_alias": "下降到位",
            }]),
            _step(10, "cylinder", related=5, name="上升"),
            _step(18, "cylinder", related=5, name="再下降", detections=[{
                "type": "磁性开关", "signal_type": "DI常开", "signal_alias": "再次到位",
            }]),
            _step(6, "valve", name="吸住"),
            _step(22, "valve", related=6, name="松开"),
        ]
        got = count_linked_executor_io(nodes)
        self.assertEqual(got["devices"], 2)
        self.assertEqual(got["do"], 2)
        self.assertEqual(got["cylinder_valve_do"], 2)
        # #18 没填方向。别名「再次到位」对不上端，按旧口径每条计。数据留着。
        self.assertEqual(nodes[2]["detections"][0]["signal_alias"], "再次到位")
        self.assertEqual(got["di"], 2)

    def test_linked_legacy_pulse_servos_are_one_high_speed_do(self):
        nodes = [
            _step(1, "servo", control_mode="脉冲控制", function="other", name="送袋"),
            _step(2, "servo", related=1, control_mode="脉冲控制", name="回位"),
        ]
        got = count_linked_executor_io(nodes)
        self.assertEqual(got["devices"], 1)
        self.assertEqual(got["di"], 0)
        self.assertEqual(got["do"], 1)
        self.assertEqual(got["hs_do"], 1)

    def test_same_direction_reuses_detection_and_keeps_the_copy(self):
        # 再次下降自己也抄了一条检测。同方向沿用 #5，DI 只计 1。数组不许被计数清掉。
        nodes = [
            _step(5, "cylinder", name="下降", detections=[_det("下降到位")]),
            _step(18, "cylinder", related=5, name="再下降", direction="same", detections=[_det("再下降到位")]),
        ]
        before = json.loads(json.dumps(nodes))
        got = count_linked_executor_io(nodes)
        self.assertEqual(got["di"], 1)
        self.assertEqual(got["do"], 1)
        self.assertEqual(nodes, before)
        self.assertEqual(nodes[1]["executors"][0]["type"], "cylinder")
        self.assertEqual(len(nodes[1]["detections"]), 1)
        self.assertTrue(inherits_linked_detection(nodes[1]))

    def test_reverse_counts_each_detection(self):
        nodes = [
            _step(5, "cylinder", name="下降", detections=[_det("下降到位")]),
            _step(10, "cylinder", related=5, name="上升", direction="reverse", detections=[_det("上升到位")]),
        ]
        got = count_linked_executor_io(nodes)
        self.assertEqual(got["di"], 2)
        self.assertEqual(got["do"], 1)
        self.assertFalse(inherits_linked_detection(nodes[1]))
        self.assertEqual(len(nodes[1]["detections"]), 1)

    def test_servo_same_position_detection_not_counted_twice(self):
        nodes = [
            _step(1, "servo", name="送袋", io=_PULSE_FULL, detections=[_det("接袋位")]),
            _step(2, "servo", related=1, name="再送", direction="same", same_position=True, io=_PULSE_FULL, detections=[_det("接袋位")]),
        ]
        before = json.loads(json.dumps(nodes))
        got = count_linked_executor_io(nodes)
        # 勾选 3 DI 取并集，检测只计送袋那一条。
        self.assertEqual(got, {"devices": 1, "di": 4, "do": 3, "hs_di": 0, "hs_do": 1, "cylinder_valve_do": 0})
        self.assertEqual(nodes, before)

    def test_servo_other_position_counts_its_own_detection(self):
        nodes = [
            _step(1, "servo", name="送袋", io=_PULSE_FULL, detections=[_det("接袋位")]),
            _step(2, "servo", related=1, name="放到另一处", direction="same", same_position=False, io=_PULSE_FULL, detections=[_det("放袋位")]),
        ]
        got = count_linked_executor_io(nodes)
        self.assertEqual(got["di"], 5)
        self.assertEqual(got["devices"], 1)
        self.assertEqual(len(nodes[1]["detections"]), 1)

    def test_pushrod_same_and_other_position(self):
        same = [
            _step(1, "electric_actuator", name="推出", io=_PUSHROD_FULL, detections=[_det("伸出位")]),
            _step(2, "electric_actuator", related=1, name="再推", direction="same", same_position=True, io=_PUSHROD_FULL, detections=[_det("伸出位")]),
        ]
        other = [
            _step(1, "electric_actuator", name="推出", io=_PUSHROD_FULL, detections=[_det("伸出位")]),
            _step(2, "electric_actuator", related=1, name="推到另一处", direction="same", same_position=False, io=_PUSHROD_FULL, detections=[_det("中位")]),
        ]
        self.assertEqual(count_linked_executor_io(same)["di"], 3)
        self.assertEqual(count_linked_executor_io(other)["di"], 4)
        self.assertEqual(len(same[1]["detections"]), 1)


class JsParityTest(unittest.TestCase):
    def test_browser_helper_matches_the_three_examples(self):
        script = r"""
const io = require("./static/js/executor-io.js");
function same(got, di, dout, hsDi, hsDo, label) {
  const ok = got.di === di && got.do === dout && got.hs_di === hsDi && got.hs_do === hsDo;
  if (!ok) {
    console.error(label, JSON.stringify(got));
    process.exit(1);
  }
}
same(io.countExecutorIo({
  type: "servo",
  io_config: { control_bus: "bus", di_home: true, di_limit_pos: true, di_limit_neg: true, do_pulse: true }
}), 3, 0, 0, 0, "bus");
same(io.countExecutorIo({
  type: "servo",
  io_config: {
    control_bus: "pulse",
    di_limit_pos: true, di_limit_neg: true, di_alarm: true,
    do_pulse: true, do_direction: true, do_alarm_reset: true
  }
}), 3, 3, 0, 1, "pulse");
same(io.countExecutorIo({
  type: "electric_actuator",
  io_config: { hs_di_1: true, hs_di_2: true, do_extend: true, do_retract: true }
}), 2, 2, 2, 0, "pushrod");
same(io.countExecutorIo({ type: "servo", control_mode: "脉冲控制" }), 0, 1, 0, 1, "legacy");
const empty = io.normalizeIoConfig({});
if (empty !== null) {
  console.error("empty io_config should drop", empty);
  process.exit(1);
}
const kept = io.normalizeIoConfig({ control_bus: "pulse" });
if (!kept || kept.control_bus !== "pulse" || kept.do_pulse !== false) {
  console.error("explicit pulse must stay", JSON.stringify(kept));
  process.exit(1);
}
"""
        result = subprocess.run(
            ["node", "-e", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_panel_hides_sections_without_clearing_lists(self):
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
vm.runInContext(fs.readFileSync("static/js/editor.js", "utf8"), context);

function ruleOf(node) { return context.sectionRuleFor(node); }
function must(cond, label) {
  if (!cond) { console.error(label); process.exit(1); }
}
["direction", "samePosition", "exec", "detect", "function", "fail", "timeout", "duration", "motion"].forEach(function (id) {
  const row = context.panelSectionById(id);
  must(row && row.preserve === true, id + " must preserve data when hidden");
});

const cylinder = {
  type: "step",
  function: "actuator_output",
  executors: [{ type: "cylinder", model: "ABC", control_mode: "单电控" }],
  detections: [{ type: "磁性开关", signal_type: "DI常开", signal_alias: "再下降" }],
  flow: { related_action_id: 5, action_direction: "same", same_position: null }
};
let rule = ruleOf(cylinder);
must(rule.fn === false && rule.exec === false && rule.det === false, "same cylinder hides role, executor, detection");
must(rule.motion === false, "cylinder does not ask how the servo runs");
must(rule.direction === true && rule.samePosition === false && rule.related === true, "same cylinder shows direction");
must(rule.fail === true && rule.timeout === true && rule.alarm === true && rule.duration === true, "linked step keeps fail, timeout, alarm, duration");

const keptExec = context.keepHiddenList(false, [], cylinder.executors);
const keptDet = context.keepHiddenList(false, [], cylinder.detections);
must(keptExec.length === 1 && keptExec[0].model === "ABC", "hidden executor list is the memory copy");
must(keptDet.length === 1 && keptDet[0].signal_alias === "再下降", "hidden detection list is the memory copy");
must(cylinder.executors.length === 1 && cylinder.detections.length === 1, "keepHiddenList does not empty the node");

rule = ruleOf(Object.assign({}, cylinder, { flow: { related_action_id: 5, action_direction: "reverse", same_position: true } }));
must(rule.det === false && rule.exec === false && rule.samePosition === false, "linked cylinder hides the detection editor");
must(cylinder.detections.length === 1 && cylinder.detections[0].signal_alias === "再下降", "hiding the editor does not delete stored detections");

const servoSame = {
  type: "step", function: "actuator_output",
  executors: [{ type: "servo" }],
  detections: [{ type: "光电", signal_type: "DI常开", signal_alias: "位" }],
  flow: { related_action_id: 1, action_direction: "same", same_position: true }
};
rule = ruleOf(servoSame);
must(rule.det === false && rule.samePosition === true && rule.exec === false, "servo same place hides detection");
servoSame.flow = { related_action_id: 1, action_direction: "same", same_position: false };
rule = ruleOf(servoSame);
must(rule.det === true && rule.samePosition === true, "servo other place shows detection");

const decision = {
  type: "decision", function: "status_feedback",
  executors: [], detections: [{ type: "压力开关", signal_type: "DI常开", signal_alias: "压力" }],
  flow: { related_action_id: null, max_retry_count: 3 }
};
rule = ruleOf(decision);
must(rule.related === true && rule.det === true && rule.retry === true, "decision can link, and keeps detection until it waits on a heater");
must(rule.duration === false && rule.timeout === true, "decision keeps the alarm limit and does not ask hold time");
must(rule.alarm === true, "alarm stays on non-structure blocks");

const merged = {
  type: "merge", function: "actuator_output",
  executors: [{ type: "cylinder", model: "ABC" }],
  detections: [{ type: "磁性开关", signal_alias: "还在", signal_type: "DI常开" }],
  flow: { related_action_id: 5, action_direction: "reverse", on_fail_action: "alarm_stop", timeout_ms: 5000 }
};
rule = ruleOf(merged);
must(rule.fail === false && rule.timeout === false && rule.duration === false && rule.structLinkedLine === true, "structure hides fail/timeout/duration and keeps the link line");
must(rule.exec === false && rule.det === false && merged.executors.length === 1, "structure hide does not drop executors");

const branch = { type: "branch", function: "other", executors: [], detections: [], flow: {} };
rule = ruleOf(branch);
must(rule.structure === true && rule.exec === false && rule.det === false && rule.fail === false, "branch stays a structure block");

const fork = {
  type: "branch",
  outcomes: [
    { condition: "", target_node: 24, action_type: "on_success" },
    { condition: "keep", target_node: 10, action_type: "on_fail" }
  ],
  flow: { on_success_next_step: 24, on_fail_next_step: 10, alarm_tag: "留着", timeout_ms: 5000, on_fail_action: "alarm_stop" }
};
context.normalizeBranchOutcomes(fork);
must(fork.flow.on_success_next_step === null && fork.flow.on_fail_next_step === null, "branch clears the single next");
must(fork.flow.alarm_tag === "留着", "branch keeps alarm text");
must(fork.flow.join_mode === null, "branch is not a join");
must(fork.outcomes.length === 2, "both fork targets stay");
must(fork.outcomes[0].action_type === "parallel" && fork.outcomes[0].target_node === 24, "first line is parallel");
must(fork.outcomes[1].target_node === 10 && fork.outcomes[1].condition === "keep", "second line keeps its note");

const step = {
  type: "step",
  outcomes: [{ condition: "", target_node: 24, action_type: "on_success" }],
  flow: { on_success_next_step: 24, on_fail_action: "alarm_stop", timeout_ms: 5000 }
};
must(context.successTargetOf(step) === 24, "a step still has one success target");
context.ensureFlow(step);
must(step.flow.join_mode === null, "a step is not a join");
const join = { type: "merge", flow: { on_success_next_step: 4, on_fail_action: "alarm_stop", timeout_ms: 5000 } };
context.ensureFlow(join);
must(join.flow.join_mode === "and" && join.flow.on_success_next_step === 4, "merge join waits for every incoming line");

const held = { type: "step", name: "取袋吸盘动作2S", flow: { duration_ms: 2000, timeout_ms: 5000, on_success_next_step: 10 } };
context.ensureFlow(held);
must(held.flow.duration_ms === 2000 && held.flow.timeout_ms === 5000, "ensureFlow keeps hold time and timeout apart");
must(context.durationSecondsText(2000) === "2" && context.durationSecondsText(500) === "0.5", "panel shows seconds");
must(context.durationMsFromSecondsInput("2") === 2000 && context.durationMsFromSecondsInput("0.5") === 500, "seconds become milliseconds");
must(context.durationMsFromSecondsInput("") === null && context.durationMsFromSecondsInput("0") === undefined, "empty is no fixed duration");
const named = { type: "step", name: "延时0.5s", flow: { timeout_ms: 5000 } };
context.ensureFlow(named);
must(named.flow.duration_ms === null && named.name === "延时0.5s", "do not parse seconds out of the step name");
held.type = "merge";
context.ensureFlow(held);
must(held.flow.duration_ms === 2000 && context.sectionRuleFor(held).duration === false, "hiding the field does not delete the hold time");
const decisionHeld = { type: "decision", flow: { duration_ms: 500, timeout_ms: 5000 } };
context.ensureFlow(decisionHeld);
must(decisionHeld.flow.duration_ms === 500 && context.sectionRuleFor(decisionHeld).duration === false, "decision keeps a stored hold time");

const oldServo = context.normalizeExecutorItem({ type: "servo", control_mode: "脉冲控制" });
must(!oldServo.motion && oldServo.control_mode === "脉冲控制", "old servo loads with empty motion");
const filled = context.normalizeExecutorItem({
  type: "servo",
  model: "X",
  motion: {
    mode: "position", target: -3.5, unit: "mm", position_ref: "relative",
    confirm_detection: { index: 1, signal_alias: "到位" }
  }
});
must(filled.model === "X" && filled.motion.target === -3.5 && filled.motion.position_ref === "relative", "normalizer keeps the position");
must(filled.motion.confirm_detection.index === 1 && filled.motion.confirm_detection.signal_alias === "到位", "switch ref is kept");
must(context.normalizeMotion({}) === null && context.normalizeMotion({ unit: "mm" }) === null, "blank motion is not stored");
must(context.normalizeMotion({ mode: "velocity", speed: 0, stop_detection: { index: 0, signal_alias: "停" } }).speed === 0, "zero speed is a real value");

const dets = [{ signal_alias: "别的" }, { signal_alias: "到位" }];
must(context.resolveDetectionRef(dets, { index: 0, signal_alias: "到位" }) === 1, "alias follows the switch after reorder");
must(context.resolveDetectionRef([{ signal_alias: "新名字" }], { index: 0, signal_alias: "旧名字" }) === 0, "lost alias falls back to index");
must(context.resolveDetectionRef([], { index: 3, signal_alias: "没了" }) === null, "broken ref does not invent a detection");
must(context.resolveDetectionRef([{ signal_alias: "到位" }, { signal_alias: "到位" }], { index: 1, signal_alias: "到位" }) === 1, "duplicate alias keeps the original index");

const motionStep = {
  type: "step", function: "other",
  executors: [{ type: "servo", control_mode: "脉冲控制" }],
  detections: [{ type: "光电", signal_type: "DI常开", signal_alias: "到位" }],
  flow: {}
};
rule = ruleOf(motionStep);
must(rule.motion === true && rule.exec === true, "servo step shows motion");
const pushrod = {
  type: "step", function: "actuator_output",
  executors: [{ type: "electric_actuator" }],
  detections: [], flow: {}
};
must(ruleOf(pushrod).motion === false, "pushrod does not ask motion");

const linkedMotion = {
  type: "step", function: "actuator_output",
  executors: [{ type: "servo", motion: { mode: "velocity", speed: 20, unit: "", position_ref: null, target: null, confirm_detection: null, stop_detection: { index: 0, signal_alias: "停" } } }],
  detections: [{ signal_alias: "停", type: "光电", signal_type: "DI常开" }],
  flow: { related_action_id: 1, action_direction: "same", same_position: true }
};
rule = ruleOf(linkedMotion);
must(rule.motion === true && rule.exec === false && rule.det === false, "linked servo still shows motion while the executor card is hidden");
must(linkedMotion.executors[0].motion.speed === 20, "showing the section does not rewrite motion");
const hiddenCopy = context.keepHiddenList(false, [], linkedMotion.executors);
must(hiddenCopy[0].motion.stop_detection.signal_alias === "停", "empty executor DOM does not drop motion");

const stopServo = {
  type: "step", function: "actuator_output",
  executors: [{ type: "servo", motion: { mode: "velocity", speed: 20, stop_detection: { index: 0, signal_alias: "停" }, confirm_detection: { index: 1, signal_alias: "到位" } } }],
  detections: [{ signal_alias: "停", type: "光电", signal_type: "DI常开" }],
  flow: { related_action_id: 1, action_direction: "stop", same_position: true }
};
rule = ruleOf(stopServo);
must(rule.direction === true && rule.samePosition === false && rule.motion === false && rule.exec === false && rule.det === false, "servo stop hides position, motion, executor and detection");
must(stopServo.flow.same_position === true && stopServo.executors[0].motion.stop_detection.signal_alias === "停", "hiding stop does not clear stored answers");
context.ensureFlow(stopServo);
must(stopServo.flow.action_direction === "stop" && stopServo.flow.same_position === true, "ensureFlow keeps stop");
must(context.offersStopDirection(stopServo) === true, "servo can choose stop");

const stopRod = {
  type: "step", function: "actuator_output",
  executors: [{ type: "electric_actuator" }],
  detections: [{ signal_alias: "端", type: "霍尔", signal_type: "DI常开" }],
  flow: { related_action_id: 1, action_direction: "stop", same_position: false }
};
rule = ruleOf(stopRod);
must(rule.direction === true && rule.samePosition === false && rule.motion === false && rule.det === false, "pushrod stop hides position and detection");
must(context.offersStopDirection(stopRod) === true, "pushrod can choose stop");
must(context.offersStopDirection(cylinder) === false, "cylinder has no stop");

const homeServo = {
  type: "step", function: "actuator_output",
  executors: [{ type: "servo", motion: { mode: "velocity", speed: 20, speed_source: "register", speed_register: "D200" } }],
  detections: [{ signal_alias: "回原完成", type: "光电", signal_type: "DI常开" }],
  flow: { related_action_id: 1, action_direction: "home", same_position: true }
};
rule = ruleOf(homeServo);
must(rule.direction === true && rule.samePosition === false && rule.motion === false && rule.exec === false && rule.det === false, "servo home hides position, motion, executor and detection");
must(homeServo.flow.same_position === true && homeServo.executors[0].motion.speed_register === "D200", "hiding home does not clear stored answers");
context.ensureFlow(homeServo);
must(homeServo.flow.action_direction === "home" && homeServo.flow.same_position === true, "ensureFlow keeps home");
must(context.offersStopDirection(homeServo) === true, "servo can choose home");
const homeRod = {
  type: "step", function: "actuator_output",
  executors: [{ type: "electric_actuator" }],
  detections: [],
  flow: { related_action_id: 1, action_direction: "home" }
};
must(ruleOf(homeRod).motion === false && ruleOf(homeRod).det === false, "pushrod home hides motion and detection");
must(context.offersStopDirection(homeRod) === true && context.offersStopDirection(cylinder) === false, "only servo and pushrod offer home");
const regMotion = context.normalizeMotion({ mode: "velocity", speed_source: "register", speed_register: " D200 " });
must(regMotion.speed_source === "register" && regMotion.speed_register === "D200" && regMotion.speed === null, "register speed is kept and a blank number stays blank");
must(context.normalizeMotion({ speed_source: "fixed", speed_register: "  " }) === null, "fixed speed with no number is not stored");
const oldMotion = context.normalizeMotion({ mode: "position", target: 3 });
must(oldMotion.speed_source === "" && oldMotion.speed_register === "" && oldMotion.target === 3, "old motion stays a fixed value");
const cardSrc = context.buildMotionCard.toString();
must(cardSrc.indexOf("停止信号") < 0 && cardSrc.indexOf("到位确认") < 0, "velocity and position cards do not ask for those switches");
must(cardSrc.indexOf("速度") >= 0 && cardSrc.indexOf("目标位置") >= 0, "speed and target stay");
const keptSwitches = context.normalizeMotion({ mode: "velocity", speed: 30, stop_detection: { index: 0, signal_alias: "停" }, confirm_detection: { index: 1, signal_alias: "到位" } });
must(keptSwitches.speed === 30 && keptSwitches.stop_detection.signal_alias === "停" && keptSwitches.confirm_detection.signal_alias === "到位", "old switches stay in the data");

const parked = {
  type: "merge",
  executors: [{ type: "servo", motion: { mode: "position", target: 8, unit: "mm", position_ref: "absolute" } }],
  detections: [], flow: {}
};
must(context.sectionRuleFor(parked).motion === false, "structure hides motion");
context.ensureFlow(parked);
must(parked.executors[0].motion.target === 8, "ensureFlow does not drop executor motion");
must(context.normalizeExecutorItem(parked.executors[0]).motion.target === 8, "normalizer keeps hidden motion");
const commitSrc = context.commitServoMotion.toString();
must(commitSrc.indexOf("syncNodeAll") >= 0 && commitSrc.indexOf("debouncedSync") < 0, "motion save writes the whole node");
"""
        result = subprocess.run(
            ["node", "-e", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)


class SchemaVersionUpgradeTest(unittest.TestCase):
    def test_editor_export_writes_the_current_version_constant(self):
        text = (ROOT / "static" / "js" / "editor.js").read_text(encoding="utf-8")
        self.assertIn('const SCHEMA_VERSION = "1.18";', text)
        self.assertIn("schema_version: SCHEMA_VERSION", text)
        self.assertNotIn('schema_version: project.schema_version', text)

    def test_old_project_file_is_rewritten_to_the_current_version(self):
        import config
        from core.data_store import load_project_file

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "project.json"
            path.write_text(json.dumps({
                "schema_version": "1.6",
                "project": {"name": "__t_proj__", "equipment_name": "__t_eq__"},
                "manual_additions": [{"name": "灯", "type": "indicator"}],
            }, ensure_ascii=False), encoding="utf-8")
            old = config.PROJECT_JSON
            try:
                config.PROJECT_JSON = str(path)
                loaded = load_project_file()
            finally:
                config.PROJECT_JSON = old
            self.assertEqual(loaded["schema_version"], "1.18")
            self.assertEqual(loaded["project"]["name"], "__t_proj__")
            self.assertEqual(loaded["manual_additions"][0]["name"], "灯")
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema_version"], "1.18")
            self.assertEqual(saved["project"]["equipment_name"], "__t_eq__")

    def test_old_node_keeps_direction_and_branch_lists_every_target(self):
        # 用户导出的文件顶上写着 1.6，节点里却已经有 1.9 的动作方向。升级不能改掉方向。
        step = _normalize_node({
            "node_id": 10,
            "name": "取袋气缸上升到位",
            "type": "step",
            "notes": "保留备注",
            "function": "actuator_output",
            "executors": [{"type": "cylinder", "model": "CDQ2B32-20D"}],
            "detections": [],
            "flow": {
                "on_success_next_step": 12,
                "related_action_id": 5,
                "action_direction": "reverse",
                "timeout_ms": 8000,
            },
            "outcomes": [{"condition": "", "target_node": 12, "action_type": "on_success"}],
        })
        self.assertEqual(step["notes"], "保留备注")
        self.assertEqual(step["flow"]["action_direction"], "reverse")
        self.assertIsNone(step["flow"]["same_position"])
        self.assertEqual(step["flow"]["on_success_next_step"], 12)
        self.assertEqual(step["flow"]["timeout_ms"], 8000)
        self.assertIsNone(step["flow"]["duration_ms"])
        self.assertEqual(step["flow"]["related_action_id"], 5)
        self.assertIsNone(step["flow"]["join_mode"])
        self.assertEqual(step["executors"][0]["model"], "CDQ2B32-20D")
        self.assertEqual(step["outcomes"][0]["target_node"], 12)
        self.assertFalse(inherits_linked_detection(step))

        bare = _normalize_node({
            "node_id": 1,
            "name": "旧步骤",
            "type": "step",
            "flow": {"on_success_next_step": 2},
        })
        self.assertIsNone(bare["flow"]["action_direction"])
        self.assertIsNone(bare["flow"]["same_position"])
        self.assertIsNone(bare["flow"]["duration_ms"])
        self.assertEqual(bare["flow"]["on_success_next_step"], 2)
        self.assertEqual(bare["flow"]["alarm_tag"], "")

        branch = _normalize_node({
            "node_id": 30,
            "name": "分支",
            "type": "branch",
            "flow": {
                "on_success_next_step": 24,
                "on_fail_next_step": 10,
                "alarm_tag": "不要丢",
            },
            "outcomes": [
                {"condition": "", "target_node": 24, "action_type": "on_success"},
                {"condition": "备注", "target_node": 16, "action_type": "on_success"},
            ],
        })
        self.assertIsNone(branch["flow"]["on_success_next_step"])
        self.assertIsNone(branch["flow"]["on_fail_next_step"])
        self.assertEqual(branch["flow"]["alarm_tag"], "不要丢")
        self.assertIsNone(branch["flow"]["join_mode"])
        self.assertEqual(
            [(item["target_node"], item["action_type"], item["condition"]) for item in branch["outcomes"]],
            [(24, "parallel", ""), (16, "parallel", "备注"), (10, "parallel", "")],
        )

    def test_duration_is_hold_time_and_names_are_not_parsed(self):
        held = _normalize_node({
            "node_id": 6,
            "name": "取袋吸盘动作2S",
            "type": "step",
            "executors": [{"type": "valve", "control_mode": "单电控"}],
            "flow": {"timeout_ms": 5000, "duration_ms": 2000, "on_success_next_step": 10},
        })
        self.assertEqual(held["name"], "取袋吸盘动作2S")
        self.assertEqual(held["flow"]["duration_ms"], 2000)
        self.assertEqual(held["flow"]["timeout_ms"], 5000)
        self.assertEqual(held["flow"]["on_success_next_step"], 10)
        self.assertEqual(held["executors"][0]["type"], "valve")

        named = _normalize_node({
            "node_id": 23,
            "name": "延时0.5s",
            "type": "step",
            "flow": {"timeout_ms": 5000, "on_success_next_step": 28, "on_fail_action": "ignore"},
        })
        self.assertIsNone(named["flow"]["duration_ms"])
        self.assertEqual(named["name"], "延时0.5s")
        self.assertEqual(named["flow"]["timeout_ms"], 5000)
        self.assertEqual(named["flow"]["on_success_next_step"], 28)

        half = _normalize_node({
            "node_id": 23,
            "name": "延时0.5s",
            "type": "step",
            "flow": {"duration_ms": 500.0, "timeout_ms": 5000},
        })
        self.assertEqual(half["flow"]["duration_ms"], 500)

        cleared = _normalize_node({
            "node_id": 1,
            "name": "坏值",
            "type": "step",
            "flow": {"duration_ms": 0, "timeout_ms": 1000, "alarm_tag": "留着"},
        })
        self.assertIsNone(cleared["flow"]["duration_ms"])
        self.assertEqual(cleared["flow"]["timeout_ms"], 1000)
        self.assertEqual(cleared["flow"]["alarm_tag"], "留着")
        self.assertIsNone(_normalize_node({
            "node_id": 2, "name": "布尔", "type": "step",
            "flow": {"duration_ms": False, "timeout_ms": 5000},
        })["flow"]["duration_ms"])

        merge = _normalize_node({
            "node_id": 3,
            "name": "汇合1",
            "type": "merge",
            "flow": {"duration_ms": 500, "on_success_next_step": 4},
        })
        self.assertEqual(merge["flow"]["duration_ms"], 500)
        self.assertEqual(merge["flow"]["join_mode"], "and")
        self.assertEqual(merge["flow"]["on_success_next_step"], 4)

    def test_flow3_v110_loads_with_empty_duration_and_same_io(self):
        raw = json.loads((ROOT / "tests" / "fixtures" / "flow3_v110.json").read_text(encoding="utf-8"))
        self.assertEqual(raw["schema_version"], "1.10")
        self.assertEqual(len(raw["nodes"]), 29)
        nodes = [_normalize_node(node) for node in raw["nodes"]]
        self.assertTrue(all(node["flow"]["duration_ms"] is None for node in nodes))
        by_id = {node["node_id"]: node for node in nodes}
        self.assertEqual(by_id[6]["name"], "取袋吸盘动作2S")
        self.assertEqual(by_id[6]["flow"]["timeout_ms"], 5000)
        self.assertEqual(by_id[6]["flow"]["on_success_next_step"], 10)
        self.assertEqual(by_id[6]["executors"][0]["type"], "valve")
        self.assertEqual(by_id[23]["name"], "延时0.5s")
        self.assertEqual(by_id[23]["flow"]["on_fail_action"], "ignore")
        self.assertEqual(by_id[23]["flow"]["on_success_next_step"], 28)
        linked = count_linked_executor_io(nodes)
        self.assertEqual(linked["di"], 12)
        self.assertEqual(linked["do"], 6)
        servo = by_id[24]["executors"][0]
        self.assertEqual(servo["type"], "servo")
        self.assertIsNone(servo.get("motion"))
        self.assertTrue(servo["io_config"]["do_pulse"])
        self.assertTrue(servo["io_config"]["di_home"])
        self.assertEqual(count_executor_io(servo)["di"], 4)
        self.assertEqual(count_executor_io(servo)["do"], 3)

    def test_plain_name_sync_does_not_carry_flow(self):
        text = (ROOT / "static" / "js" / "editor.js").read_text(encoding="utf-8")
        sync = text.split("function debouncedSync", 1)[1].split("function syncNodeAll", 1)[0]
        self.assertNotIn("duration_ms", sync)
        self.assertNotIn("flow:", sync)
        flow_sync = text.split("function debouncedFlowSync", 1)[1].split("function bindFlowBindings", 1)[0]
        self.assertIn("flow: n.flow", flow_sync)
        all_sync = text.split("function syncNodeAll", 1)[1].split("function selectNode", 1)[0]
        self.assertIn("flow: n.flow", all_sync)

    def test_motion_save_uses_full_node_sync(self):
        text = (ROOT / "static" / "js" / "editor.js").read_text(encoding="utf-8")
        body = text.split("function commitServoMotion", 1)[1].split("\nfunction ", 1)[0]
        self.assertIn("syncNodeAll", body)
        self.assertNotIn("debouncedSync", body)
        self.assertNotIn("debouncedFlowSync", body)


class ServoMotionTest(unittest.TestCase):
    def test_old_executor_omits_empty_motion(self):
        cleaned = _clean_executor({"type": "servo", "control_mode": "脉冲控制"})
        self.assertNotIn("motion", cleaned)
        self.assertIsNone(normalize_motion(None))
        self.assertIsNone(normalize_motion({}))
        self.assertIsNone(normalize_motion({"unit": "mm"}))
        self.assertEqual(
            count_executor_io(cleaned),
            {"di": 0, "do": 1, "hs_di": 0, "hs_do": 1},
        )

    def test_position_and_velocity_round_trip_without_extra_io(self):
        position = _clean_executor({
            "type": "servo",
            "control_mode": "脉冲控制",
            "io_config": _PULSE_FULL,
            "motion": {
                "mode": "position",
                "target": -12.5,
                "position_ref": "relative",
                "confirm_detection": {"index": 0, "signal_alias": "到位"},
            },
        })
        self.assertEqual(position["motion"]["target"], -12.5)
        self.assertEqual(position["motion"]["unit"], "mm")
        self.assertEqual(position["motion"]["position_ref"], "relative")
        self.assertIsNone(position["motion"]["speed"])
        self.assertEqual(position["motion"]["confirm_detection"]["signal_alias"], "到位")
        self.assertIsNone(position["motion"]["stop_detection"])
        self.assertEqual(count_executor_io(position), {"di": 3, "do": 3, "hs_di": 0, "hs_do": 1})

        velocity = _clean_executor({
            "type": "servo",
            "io_config": _PULSE_FULL,
            "motion": {
                "mode": "velocity",
                "speed": 0,
                "stop_detection": {"index": 0, "signal_alias": "停"},
                "target": 80,
            },
        })
        self.assertEqual(velocity["motion"]["speed"], 0)
        self.assertEqual(velocity["motion"]["target"], 80)
        self.assertEqual(velocity["motion"]["mode"], "velocity")
        self.assertEqual(count_executor_io(velocity)["do"], 3)

    def test_switch_ref_follows_alias_then_index(self):
        dets = [_det("别的"), _det("到位")]
        self.assertEqual(resolve_detection_ref(dets, {"index": 0, "signal_alias": "到位"}), 1)
        self.assertEqual(resolve_detection_ref([_det("新名字")], {"index": 0, "signal_alias": "旧名字"}), 0)
        self.assertIsNone(resolve_detection_ref([], {"index": 3, "signal_alias": "没了"}))
        dup = [_det("到位"), _det("到位")]
        self.assertEqual(resolve_detection_ref(dup, {"index": 1, "signal_alias": "到位"}), 1)
        self.assertEqual(resolve_detection_ref(dup, {"index": 9, "signal_alias": "到位"}), 0)

    def test_confirm_and_stop_are_not_extra_points_and_links_stay(self):
        confirm = {
            "mode": "position",
            "target": 100,
            "unit": "mm",
            "position_ref": "absolute",
            "confirm_detection": {"index": 0, "signal_alias": "接袋位"},
        }
        stop = {
            "mode": "velocity",
            "speed": 40,
            "stop_detection": {"index": 0, "signal_alias": "接袋位"},
        }
        nodes = [
            _step(1, "servo", name="送袋", io=_PULSE_FULL, detections=[_det("接袋位")], motion=confirm),
            _step(2, "servo", related=1, name="再送", direction="same", same_position=True, io=_PULSE_FULL, detections=[_det("接袋位")], motion=stop),
        ]
        before = json.loads(json.dumps(nodes))
        got = count_linked_executor_io(nodes)
        self.assertEqual(got, {"devices": 1, "di": 4, "do": 3, "hs_di": 0, "hs_do": 1, "cylinder_valve_do": 0})
        self.assertEqual(nodes, before)
        self.assertTrue(inherits_linked_detection(nodes[1]))
        self.assertEqual(nodes[1]["flow"]["action_direction"], "same")
        self.assertTrue(nodes[1]["flow"]["same_position"])

        alone = [_step(1, "servo", name="送袋", io=_PULSE_FULL, detections=[_det("到位")], motion=confirm)]
        self.assertEqual(count_linked_executor_io(alone)["di"], 4)
        normalized = _normalize_node(alone[0])
        self.assertEqual(normalized["executors"][0]["motion"]["target"], 100)
        self.assertEqual(normalized["executor"]["motion"]["mode"], "position")
        self.assertEqual(count_linked_executor_io([normalized])["di"], 4)
        self.assertEqual(count_linked_executor_io([normalized])["do"], 3)

    def test_loaded_node_keeps_direction_when_motion_is_empty(self):
        step = _normalize_node({
            "node_id": 10,
            "name": "伺服回位",
            "type": "step",
            "function": "actuator_output",
            "executors": [{"type": "servo", "control_mode": "脉冲控制", "model": "保留"}],
            "detections": [_det("原点")],
            "flow": {
                "related_action_id": 5,
                "action_direction": "reverse",
                "timeout_ms": 8000,
                "duration_ms": 2000,
            },
        })
        self.assertNotIn("motion", step["executors"][0])
        self.assertEqual(step["executors"][0]["model"], "保留")
        self.assertEqual(step["flow"]["action_direction"], "reverse")
        self.assertEqual(step["flow"]["duration_ms"], 2000)
        self.assertEqual(step["detections"][0]["signal_alias"], "原点")
        self.assertFalse(inherits_linked_detection(step))

    def test_stop_step_adds_no_io_and_old_switches_stay(self):
        running = {
            "mode": "velocity",
            "speed": 25,
            "stop_detection": {"index": 0, "signal_alias": "停"},
            "confirm_detection": {"index": 1, "signal_alias": "到位"},
        }
        parent = _step(
            1, "servo", name="伺服输送送袋子", io=_PULSE_FULL,
            detections=[_det("到位")], motion=running,
        )
        alone = count_linked_executor_io([parent])
        stop = _step(
            2, "servo", related=1, name="伺服送袋停止", direction="stop",
            same_position=True, io=_PULSE_FULL, detections=[_det("多出来的")],
            motion={"mode": "position", "target": 8, "confirm_detection": {"index": 0, "signal_alias": "到位"}},
        )
        both = count_linked_executor_io([parent, stop])
        self.assertEqual(both["devices"], 1)
        self.assertEqual(both["di"], alone["di"])
        self.assertEqual(both["do"], alone["do"])
        self.assertEqual(both["hs_do"], alone["hs_do"])
        self.assertEqual(alone["di"], 4)
        self.assertEqual(alone["do"], 3)
        self.assertTrue(inherits_linked_detection(stop))
        self.assertFalse(inherits_linked_detection(parent))
        cleaned = _clean_executor(parent["executors"][0])
        self.assertEqual(cleaned["motion"]["speed"], 25)
        self.assertEqual(cleaned["motion"]["stop_detection"]["signal_alias"], "停")
        self.assertEqual(cleaned["motion"]["confirm_detection"]["signal_alias"], "到位")
        self.assertEqual(stop["flow"]["action_direction"], "stop")
        self.assertTrue(stop["flow"]["same_position"])
        self.assertEqual(stop["executors"][0]["motion"]["target"], 8)

        rod = _step(1, "electric_actuator", name="推出", io=_PUSHROD_FULL, detections=[_det("伸出位")])
        rod_stop = _step(
            2, "electric_actuator", related=1, name="推杆停止", direction="stop",
            io=_PUSHROD_FULL, detections=[_det("多出来的")],
        )
        rod_alone = count_linked_executor_io([rod])
        rod_both = count_linked_executor_io([rod, rod_stop])
        self.assertEqual(rod_both["di"], rod_alone["di"])
        self.assertEqual(rod_both["do"], rod_alone["do"])
        self.assertEqual(rod_both["hs_di"], 2)
        self.assertEqual(rod_both["devices"], 1)
        self.assertTrue(inherits_linked_detection(rod_stop))

        cylinder = _step(2, "cylinder", related=5, name="上升", direction="stop", detections=[_det("上升到位")])
        # 气缸没有「停止」这一项。就算文件里写了 stop，检测也不另计，避免把停当成多占一个输入。
        self.assertTrue(inherits_linked_detection(cylinder))


class HomeAndRegisterMotionTest(unittest.TestCase):
    def test_home_adds_no_io_and_origin_done_is_a_separate_detection(self):
        self.assertIn("home", ACTION_DIRECTIONS)
        self.assertEqual(ACTION_DIRECTIONS, ("same", "reverse", "stop", "home"))
        parent = _step(
            1, "servo", name="伺服输送", io=_PULSE_FULL,
            detections=[_det("到位")],
            motion={"mode": "velocity", "speed": 25},
        )
        alone = count_linked_executor_io([parent])
        home = _step(
            2, "servo", related=1, name="伺服回原点", direction="home",
            same_position=True, io=_PULSE_FULL, detections=[_det("不要另计")],
            motion={"mode": "position", "target": 0},
        )
        both = count_linked_executor_io([parent, home])
        self.assertEqual(both["devices"], 1)
        self.assertEqual(both["di"], alone["di"])
        self.assertEqual(both["do"], alone["do"])
        self.assertEqual(both["hs_do"], alone["hs_do"])
        self.assertTrue(inherits_linked_detection(home))
        self.assertFalse(inherits_linked_detection(parent))
        self.assertEqual(home["flow"]["action_direction"], "home")
        self.assertTrue(home["flow"]["same_position"])

        rod = _step(1, "electric_actuator", name="推出", io=_PUSHROD_FULL, detections=[_det("伸出位")])
        rod_home = _step(
            2, "electric_actuator", related=1, name="推杆回原点", direction="home",
            io=_PUSHROD_FULL, detections=[_det("多出来的")],
        )
        self.assertEqual(count_linked_executor_io([rod, rod_home])["di"], count_linked_executor_io([rod])["di"])
        self.assertEqual(count_linked_executor_io([rod, rod_home])["do"], count_linked_executor_io([rod])["do"])
        self.assertTrue(inherits_linked_detection(rod_home))

        origin_done = {
            "node_id": 3,
            "name": "回原完成",
            "type": "step",
            "function": "status_feedback",
            "executors": [],
            "detections": [_det("回原完成")],
            "flow": {"related_action_id": None, "action_direction": None},
        }
        with_done = count_linked_executor_io([parent, home, origin_done])
        self.assertEqual(with_done["di"], alone["di"] + 1)
        self.assertEqual(with_done["do"], alone["do"])

        cylinder = _step(2, "cylinder", related=5, name="上升", direction="home", detections=[_det("上升到位")])
        self.assertTrue(inherits_linked_detection(cylinder))
        self.assertFalse(inherits_linked_detection({
            "type": "step",
            "flow": {"related_action_id": 5, "action_direction": "Home"},
        }))

    def test_speed_register_round_trip_adds_no_io(self):
        fixed = _clean_executor({
            "type": "servo",
            "io_config": _PULSE_FULL,
            "motion": {"mode": "velocity", "speed": 40, "speed_source": "number"},
        })
        self.assertEqual(fixed["motion"]["speed"], 40)
        self.assertEqual(fixed["motion"]["speed_source"], "")
        self.assertEqual(fixed["motion"]["speed_register"], "")

        registered = _clean_executor({
            "type": "servo",
            "io_config": _PULSE_FULL,
            "motion": {
                "mode": "velocity",
                "speed": 12,
                "speed_source": "register",
                "speed_register": "  D200  ",
            },
        })
        self.assertEqual(registered["motion"]["speed"], 12)
        self.assertEqual(registered["motion"]["speed_source"], "register")
        self.assertEqual(registered["motion"]["speed_register"], "D200")
        self.assertEqual(count_executor_io(registered), count_executor_io(fixed))

        blank_address = normalize_motion({
            "mode": "velocity",
            "speed_source": "register",
            "speed_register": "",
        })
        self.assertEqual(blank_address["speed_source"], "register")
        self.assertEqual(blank_address["speed_register"], "")
        self.assertIsNone(blank_address["speed"])
        blank_note = normalize_motion({"speed_source": "register", "speed_register": "   "})
        self.assertEqual(blank_note["speed_source"], "register")
        self.assertEqual(blank_note["speed_register"], "")
        self.assertIsNone(normalize_motion({"speed_source": "", "speed_register": "   "}))
        self.assertIsNone(normalize_motion({"speed_source": "", "speed_register": 200}))

        old = normalize_motion({"mode": "velocity", "speed": 25})
        self.assertEqual(old["speed"], 25)
        self.assertEqual(old["speed_source"], "")
        self.assertEqual(old["speed_register"], "")
        self.assertEqual(count_executor_io(_clean_executor({
            "type": "servo",
            "control_mode": "脉冲控制",
            "motion": old,
        }))["hs_do"], 1)

        loaded = _normalize_node({
            "node_id": 2,
            "name": "回原点",
            "type": "step",
            "function": "actuator_output",
            "executors": [{
                "type": "servo",
                "motion": {
                    "mode": "velocity",
                    "speed_source": "register",
                    "speed_register": "触摸屏速度设定",
                },
            }],
            "detections": [],
            "flow": {"related_action_id": 1, "action_direction": "home", "same_position": True},
        })
        self.assertEqual(loaded["flow"]["action_direction"], "home")
        self.assertTrue(loaded["flow"]["same_position"])
        self.assertEqual(loaded["executors"][0]["motion"]["speed_source"], "register")
        self.assertEqual(loaded["executors"][0]["motion"]["speed_register"], "触摸屏速度设定")
        self.assertIsNone(loaded["executors"][0]["motion"]["speed"])
        self.assertEqual(loaded["executor"]["motion"]["speed_register"], "触摸屏速度设定")

    def test_linked_detection_reuses_one_switch(self):
        origin = {
            "node_id": 1,
            "name": "取袋到位",
            "type": "step",
            "function": "status_feedback",
            "executors": [],
            "detections": [_det("取袋到位")],
            "flow": {"related_action_id": None, "action_direction": None},
        }
        reuse = {
            "node_id": 2,
            "name": "同一开关",
            "type": "step",
            "function": "status_feedback",
            "executors": [],
            "detections": [],
            "flow": {"related_action_id": 1, "action_direction": None},
        }
        alone = count_linked_executor_io([origin])
        both = count_linked_executor_io([origin, reuse])
        self.assertEqual(alone["di"], 1)
        self.assertEqual(both["di"], 1)
        self.assertEqual(both["devices"], 0)
        self.assertEqual(both["do"], 0)
        self.assertFalse(inherits_linked_detection(reuse))


if __name__ == "__main__":
    unittest.main()
