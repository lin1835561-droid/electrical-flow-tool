// 伺服 / 电动推杆勾选加总。与 core/schema.py 的 count_executor_io 同一套规则。
// 浏览器里挂在 ExecutorIo 上；node 测试用 module.exports。
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.ExecutorIo = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  var IO_CONFIG_BOOLS = [
    "di_home", "di_limit_pos", "di_limit_neg", "di_alarm",
    "do_pulse", "do_direction", "do_alarm_reset",
    "hs_di_1", "hs_di_2", "do_extend", "do_retract"
  ];
  var PULSE_KEYS = [
    "di_home", "di_limit_pos", "di_limit_neg", "di_alarm",
    "do_pulse", "do_direction", "do_alarm_reset"
  ];

  function blankIoConfig() {
    var cfg = { control_bus: "" };
    IO_CONFIG_BOOLS.forEach(function (key) { cfg[key] = false; });
    return cfg;
  }

  function normalizeIoConfig(raw) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
    var bus = (raw.control_bus === "bus" || raw.control_bus === "pulse") ? raw.control_bus : "";
    var cfg = blankIoConfig();
    cfg.control_bus = bus;
    var any = false;
    IO_CONFIG_BOOLS.forEach(function (key) {
      cfg[key] = raw[key] === true;
      if (cfg[key]) any = true;
    });
    if (!bus && !any) return null;
    return cfg;
  }

  function flag(cfg, key) {
    return !!(cfg && cfg[key] === true);
  }

  function pulseChecked(cfg) {
    var di = (flag(cfg, "di_home") ? 1 : 0)
      + (flag(cfg, "di_limit_pos") ? 1 : 0)
      + (flag(cfg, "di_limit_neg") ? 1 : 0)
      + (flag(cfg, "di_alarm") ? 1 : 0);
    var hsDo = flag(cfg, "do_pulse") ? 1 : 0;
    var dout = hsDo + (flag(cfg, "do_direction") ? 1 : 0) + (flag(cfg, "do_alarm_reset") ? 1 : 0);
    return { di: di, do: dout, hs_di: 0, hs_do: hsDo };
  }

  function specOf(ex) {
    return ex && ex.spec && typeof ex.spec === "object" ? ex.spec : {};
  }

  function specFlag(ex, key) {
    return specOf(ex)[key] === true;
  }

  function specText(ex, key) {
    var value = specOf(ex)[key];
    return typeof value === "string" ? value : "";
  }

  function formulaIo(ex, type) {
    if (type === "vacuum") {
      var breakOnly = specFlag(ex, "break_only");
      return {
        di: specFlag(ex, "vacuum_detect") ? 1 : 0,
        do: breakOnly ? 1 : (1 + (specFlag(ex, "vacuum_break") ? 1 : 0)),
        hs_di: 0,
        hs_do: 0
      };
    }
    if (type === "vfd") {
      var speed = specText(ex, "speed_mode");
      var fault = specFlag(ex, "fault_signal") ? 1 : 0;
      var vfdDo = 0;
      if (speed !== "comm") {
        vfdDo = specFlag(ex, "reversible") ? 2 : 1;
        if (speed === "multi") vfdDo += 2;
      }
      return { di: fault, do: vfdDo, hs_di: 0, hs_do: 0 };
    }
    if (type === "motor") {
      return {
        di: specFlag(ex, "thermal_relay") ? 1 : 0,
        do: specText(ex, "direction_mode") === "reversible" ? 2 : 1,
        hs_di: 0,
        hs_do: 0
      };
    }
    if (type === "heater") {
      return {
        di: specFlag(ex, "temp_reached") ? 1 : 0,
        do: specText(ex, "temp_control") === "meter" ? 0 : 1,
        hs_di: 0,
        hs_do: 0
      };
    }
    if (type === "stepper") {
      return { di: specFlag(ex, "home") ? 1 : 0, do: 2, hs_di: 0, hs_do: 1 };
    }
    if (type === "vibrator") return { di: 0, do: 1, hs_di: 0, hs_do: 0 };
    if (type.indexOf("custom:") === 0) {
      var spec = specOf(ex);
      var di = Object.prototype.hasOwnProperty.call(spec, "custom_di") ? Number(spec.custom_di) || 0 : 0;
      var dout = Object.prototype.hasOwnProperty.call(spec, "custom_do") ? Number(spec.custom_do) || 0 : 1;
      return { di: di, do: dout, hs_di: 0, hs_do: 0 };
    }
    return null;
  }

  function countExecutorIo(executor) {
    var ex = executor && typeof executor === "object" ? executor : {};
    var type = typeof ex.type === "string" ? ex.type : "";
    var cfg = ex.io_config && typeof ex.io_config === "object" ? ex.io_config : {};
    var explicit = (cfg.control_bus === "bus" || cfg.control_bus === "pulse") ? cfg.control_bus : "";

    if (type === "electric_actuator") {
      var mode = specText(ex, "actuator_mode");
      if (mode === "comm") return { di: 0, do: 0, hs_di: 0, hs_do: 0 };
      if (mode === "pulse") {
        var hsDoPulse = flag(cfg, "do_pulse") ? 1 : 0;
        return {
          di: flag(cfg, "di_home") ? 1 : 0,
          do: hsDoPulse + (flag(cfg, "do_direction") ? 1 : 0),
          hs_di: 0,
          hs_do: hsDoPulse
        };
      }
      var hs = (flag(cfg, "hs_di_1") ? 1 : 0) + (flag(cfg, "hs_di_2") ? 1 : 0);
      var actDo = (flag(cfg, "do_extend") ? 1 : 0) + (flag(cfg, "do_retract") ? 1 : 0);
      return { di: hs, do: actDo, hs_di: hs, hs_do: 0 };
    }
    var formula = formulaIo(ex, type);
    if (formula) return formula;
    if (type !== "servo") return { di: 0, do: 0, hs_di: 0, hs_do: 0 };

    if (explicit === "bus") {
      var busDi = (flag(cfg, "di_home") ? 1 : 0)
        + (flag(cfg, "di_limit_pos") ? 1 : 0)
        + (flag(cfg, "di_limit_neg") ? 1 : 0);
      return { di: busDi, do: 0, hs_di: 0, hs_do: 0 };
    }
    if (explicit === "pulse") return pulseChecked(cfg);

    var mode = typeof ex.control_mode === "string" ? ex.control_mode : "";
    var anyPulse = PULSE_KEYS.some(function (key) { return flag(cfg, key); });
    if (anyPulse) return pulseChecked(cfg);
    if (mode.indexOf("脉冲") >= 0) return { di: 0, do: 1, hs_di: 0, hs_do: 1 };
    return { di: 0, do: 1, hs_di: 0, hs_do: 0 };
  }

  function formatIoTally(executor) {
    var ex = executor && typeof executor === "object" ? executor : {};
    var t = countExecutorIo(ex);
    var cfg = ex.io_config && typeof ex.io_config === "object" ? ex.io_config : null;
    var explicit = cfg && (cfg.control_bus === "bus" || cfg.control_bus === "pulse");
    var mode = typeof ex.control_mode === "string" ? ex.control_mode : "";
    if (ex.type === "servo" && !explicit) {
      if (mode.indexOf("脉冲") >= 0 && t.hs_do === 1 && t.di === 0 && t.do === 1) {
        return "沿用旧的「脉冲控制」：1 个高速输出。勾了点之后只按勾选计算。";
      }
      if (t.di === 0 && t.do === 1 && t.hs_do === 0) {
        return "还没选控制方式：先按 1 个普通输出计。选了总线或脉冲之后只按勾选计算。";
      }
    }
    if (ex.type === "vacuum") {
      if (specFlag(ex, "break_only")) {
        return "单独的破真空阀占 1 个输出" + (t.di ? "，真空检测占 1 个输入" : "");
      }
      return "吸盘占 1 个输出" + (t.do > 1 ? "，破真空阀再占 1 个输出" : "") + (t.di ? "，真空检测占 1 个输入" : "");
    }
    if (ex.type === "stepper") {
      return "脉冲 + 方向：2 个输出（其中 1 个高速）" + (t.di ? "，原点占 1 个输入" : "");
    }
    if (ex.type === "vfd" || ex.type === "motor" || ex.type === "heater" || ex.type === "vibrator" || (ex.type || "").indexOf("custom:") === 0) {
      return "按本类型：" + t.di + " 个输入，" + t.do + " 个输出";
    }
    var text = "按勾选：" + t.di + " 个输入，" + t.do + " 个输出";
    var extra = [];
    if (t.hs_di) extra.push(t.hs_di + " 个是高速输入");
    if (t.hs_do) extra.push(t.hs_do + " 个是高速输出");
    if (extra.length) text += "（" + extra.join("，") + "）";
    return text;
  }

  return {
    IO_CONFIG_BOOLS: IO_CONFIG_BOOLS,
    blankIoConfig: blankIoConfig,
    normalizeIoConfig: normalizeIoConfig,
    countExecutorIo: countExecutorIo,
    formatIoTally: formatIoTally
  };
});
