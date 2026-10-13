"""伺服 / 电动推杆勾选加总。

跑法（在仓库根目录）::

    python -m unittest tests.test_executor_io -v
"""

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.node_api import _clean_executor, _normalize_node  # noqa: E402
from core.schema import SCHEMA_VERSION, count_executor_io, normalize_io_config  # noqa: E402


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
        path = ROOT / "data" / "nodes.json"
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
        self.assertEqual(SCHEMA_VERSION, "1.7")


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


if __name__ == "__main__":
    unittest.main()
