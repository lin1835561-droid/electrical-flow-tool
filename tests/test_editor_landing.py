"""编辑器落地行为：保存写回、回原点之外的纯逻辑、关联筛选、汇合入线槽位。

不启动浏览器。保存 / 筛选 / 槽位在 Node 里跑编辑器函数；点亮下游只核对
「刷新不退出、单击空白才退出」这段分支。
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class EditorLandingTest(unittest.TestCase):
    def test_save_filter_and_merge_slots(self):
        script = r"""
const fs = require("fs");
const vm = require("vm");

function makeEl() {
  const el = {
    className: "",
    textContent: "",
    value: "",
    style: {},
    attrs: {},
    children: [],
    classList: { toggle() {}, add() {}, remove() {} },
    setAttribute(k, v) { this.attrs[k] = v; },
    getAttribute(k) { return this.attrs[k]; },
    appendChild(child) { this.children.push(child); return child; },
    contains() { return false; },
    addEventListener() {},
    querySelector() { return null; },
    querySelectorAll() { return this.children; },
    select() {},
    focus() {},
    click() {},
    closest() { return null; }
  };
  Object.defineProperty(el, "innerHTML", {
    set() { el.children.length = 0; },
    get() { return ""; }
  });
  return el;
}

const comboList = makeEl();
const pending = new Set();
const realSetTimeout = setTimeout;
const realClearTimeout = clearTimeout;
const context = {
  console,
  process,
  harness: { pickerCalls: 0 },
  pending,
  comboList,
  setTimeout(fn, ms) {
    const id = realSetTimeout(function () {
      pending.delete(id);
      fn();
    }, ms);
    pending.add(id);
    return id;
  },
  clearTimeout(id) {
    pending.delete(id);
    realClearTimeout(id);
  },
  document: {
    readyState: "loading",
    body: makeEl(),
    activeElement: null,
    addEventListener() {},
    createElement() { return makeEl(); },
    createElementNS() { return makeEl(); },
    getElementById(id) {
      if (id === "related-action-list") return comboList;
      if (id === "related-action-input") return makeEl();
      return null;
    },
    querySelector() { return null; }
  },
  confirm() { return true; },
  fetch: async function (url) {
    const path = String(url);
    if (path.indexOf("/api/project") >= 0) {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          project: { name: "取袋机", equipment_name: "A" },
          devices: [{ device_id: "DV-1" }],
          nodes: [{ node_id: 1, name: "取袋" }]
        })
      };
    }
    if (path.indexOf("/api/nodes") >= 0) {
      return { ok: true, status: 200, json: async () => [] };
    }
    return { ok: true, status: 200, json: async () => ({ ok: true, backup: "bak.json" }) };
  }
};
context.window = context;
context.globalThis = context;
context.Blob = function Blob(parts) {
  this.parts = parts || [];
};
context.Blob.prototype.text = function () {
  return Promise.resolve(this.parts.map(function (part) { return String(part); }).join(""));
};

const mem = {};
const fakeDB = {
  createObjectStore() {},
  transaction() {
    const tx = {
      oncomplete: null,
      onerror: null,
      objectStore() {
        return {
          put(val, key) { mem[key] = val; },
          get(key) {
            const rq = { result: mem[key] };
            context.setTimeout(function () { if (rq.onsuccess) rq.onsuccess(); }, 0);
            return rq;
          }
        };
      }
    };
    context.setTimeout(function () { if (tx.oncomplete) tx.oncomplete(); }, 0);
    return tx;
  }
};
context.indexedDB = {
  open() {
    const req = { result: fakeDB };
    context.setTimeout(function () { if (req.onsuccess) req.onsuccess(); }, 0);
    return req;
  }
};
context.showSaveFilePicker = async function () {
  context.harness.pickerCalls += 1;
  const err = new Error("cancel");
  err.name = "AbortError";
  throw err;
};

vm.createContext(context);
async function main() {
const editor = fs.readFileSync("static/js/editor.js", "utf8");
const editorTest = `
(async function () {
  function must(cond, label) {
    if (!cond) throw new Error(label || "assertion failed");
  }
  function texts() {
    return comboList.children.map(function (child) { return child.textContent; });
  }

  openedFileHandle = null;
  harness.pickerCalls = 0;
  await saveOpenedProject();
  must(harness.pickerCalls === 1, "no writable handle falls back to save as");
  must(statusMessage.indexOf("已取消另存为") >= 0, statusMessage);

  harness.pickerCalls = 0;
  openedFileHandle = {
    name: "flow.json",
    createWritable() { throw new Error("should not write"); },
    queryPermission: async function () { return "prompt"; },
    requestPermission: async function () {
      const err = new Error("dismissed");
      err.name = "AbortError";
      throw err;
    }
  };
  await saveOpenedProject();
  must(harness.pickerCalls === 0, "dismissing the permission prompt must not open save as");
  must(statusMessage.indexOf("已取消保存") >= 0, statusMessage);

  harness.pickerCalls = 0;
  openedFileHandle = {
    name: "flow.json",
    createWritable() { throw new Error("should not write"); },
    queryPermission: async function () { return "prompt"; },
    requestPermission: async function () { return "denied"; }
  };
  await saveOpenedProject();
  must(harness.pickerCalls === 0, "a denied write permission must not open save as");
  must(statusMessage.indexOf("已取消保存") >= 0, statusMessage);

  let written = "";
  harness.pickerCalls = 0;
  openedFileHandle = {
    name: "取袋.json",
    queryPermission: async function () { return "granted"; },
    createWritable: async function () {
      return {
        write: async function (blob) { written = await blob.text(); },
        close: async function () {}
      };
    }
  };
  await saveOpenedProject();
  must(harness.pickerCalls === 0, "a granted handle writes the opened file");
  must(statusMessage.indexOf("已保存：取袋.json") >= 0, statusMessage);
  const saved = JSON.parse(written);
  must(saved.schema_version === "1.17", "export keeps the current schema");
  must(saved.nodes.length === 1 && saved.nodes[0].name === "取袋", "save writes the project nodes");
  must(saved.devices.length === 1, "save writes the device library");

  harness.pickerCalls = 0;
  openedFileHandle = {
    name: "取袋.json",
    queryPermission: async function () { return "granted"; },
    createWritable: async function () { throw new Error("disk full"); }
  };
  await saveOpenedProject();
  must(harness.pickerCalls === 1, "a write error still falls back to save as");

  const remembered = {
    name: "记住.json",
    createWritable: async function () { return { write: async function () {}, close: async function () {} }; },
    queryPermission: async function () { return "granted"; }
  };
  await rememberProjectFile(remembered);
  must(openedFileHandle === remembered, "opening remembers the handle");
  openedFileHandle = null;
  await restoreOpenedFileHandle();
  must(openedFileHandle === remembered, "indexedDB restores the handle");
  must(statusMessage.indexOf("已恢复工程文件") >= 0, statusMessage);
  must(statusMessage.indexOf("自动写回") >= 0, statusMessage);

  let autos = 0;
  openedFileHandle = {
    name: "记住.json",
    queryPermission: async function () { return "granted"; },
    createWritable: async function () {
      return {
        write: async function () { autos += 1; },
        close: async function () {}
      };
    }
  };
  await tryAutoWriteback();
  must(autos === 1, "edits auto-write the opened file");
  must(statusMessage.indexOf("已自动保存") >= 0, statusMessage);
  openedFileHandle.queryPermission = async function () { return "prompt"; };
  harness.pickerCalls = 0;
  await tryAutoWriteback();
  must(autos === 1, "auto-write waits instead of writing without permission");
  must(harness.pickerCalls === 0, "auto-write does not jump to save as");
  must(statusMessage.indexOf("重新授权") >= 0, statusMessage);
  must(String(scheduleFileWriteback).indexOf("2500") >= 0, "auto-write is debounced");
  must(edgePanSpeed(0) > edgePanSpeed(EDGE_PAN_ZONE), "the canvas edge pans faster the closer the pointer is");
  must(edgePanSpeed(EDGE_PAN_ZONE) > 0, "entering the edge zone already moves");

  nodes = [
    { node_id: 1, name: "当前步", type: "step", function: "actuator_output", executors: [{ type: "cylinder" }], detections: [], flow: {} },
    { node_id: 2, name: "取袋气缸下降", type: "step", function: "actuator_output", executors: [{ type: "cylinder" }], detections: [], flow: {} },
    { node_id: 3, name: "送袋伺服", type: "step", function: "actuator_output", executors: [{ type: "servo" }], detections: [], flow: {} },
    { node_id: 4, name: "取袋气缸上升", type: "step", function: "actuator_output", executors: [{ type: "cylinder" }], detections: [], flow: { related_action_id: 2, action_direction: "reverse" } }
  ];
  selectedNodeId = 1;
  renderRelatedList("取袋");
  let shown = texts();
  must(shown.length === 1 && shown[0].indexOf("取袋气缸下降") >= 0, "keyword 取袋 filters candidates: " + shown.join(" | "));
  must(shown[0].indexOf("送袋") < 0, "unrelated steps stay hidden");
  renderRelatedList("");
  shown = texts();
  must(shown.some(function (text) { return text.indexOf("不关联") >= 0; }), "clearing the keyword shows every candidate");
  must(shown.some(function (text) { return text.indexOf("送袋伺服") >= 0; }), "the servo step is a candidate");
  must(!shown.some(function (text) { return text.indexOf("上升") >= 0; }), "a step that is already linked is not listed again");

  const origin = { node_id: 7, name: "袋到位", type: "step", function: "status_feedback", executors: [], detections: [{ type: "光电传感器", signal_type: "DI常开", signal_alias: "取袋到位" }], flow: {} };
  const again = { node_id: 8, name: "再看一次", type: "step", function: "other", executors: [], detections: [{ type: "光电传感器", signal_type: "DI常开", signal_alias: "旧检测" }], flow: {} };
  nodes = [origin, again];
  selectedNodeId = 8;
  window.confirm = function () { return false; };
  must(applyRelatedAction(again, 7) === false, "refusing to overwrite does not link the detection");
  must(again.detections.length === 1 && again.detections[0].signal_alias === "旧检测", "the local detection stays");
  window.confirm = function () { return true; };
  must(applyRelatedAction(again, 7) === true, "a detection step can link to an existing detection");
  must(again.function === "status_feedback", "the linked step is a detection");
  must(again.detections.length === 0, "the switch is not copied onto this step");
  must(again.flow.related_action_id === 7 && again.flow.action_direction === null, "the link points at the existing detection");
  must(statusMessage.indexOf("同一个开关") >= 0, statusMessage);

  const actuator = { node_id: 9, name: "气缸", type: "step", function: "actuator_output", executors: [{ type: "cylinder" }], detections: [], flow: {} };
  nodes.push(actuator);
  selectedNodeId = 9;
  must(applyRelatedAction(actuator, 7) === false, "an executor step is not the same switch");
  must(!actuator.flow || actuator.flow.related_action_id == null, "the executor step stays unlinked");

  await rememberProjectFile(remembered);
  window.confirm = function () { return true; };
  await newBlankProject();
  must(openedFileHandle === null, "new project forgets the previous file");
  must(await idbGet("projectFile") === null, "new project drops the stored handle");

  Array.from(pending).forEach(function (id) { clearTimeout(id); });
})()
`;
await vm.runInContext(editor + "\n" + editorTest, context);

const svgContext = { console, document: { getElementById() { return null; }, createElementNS() { return makeEl(); } } };
vm.createContext(svgContext);
const svg = fs.readFileSync("static/js/svg-render.js", "utf8");
vm.runInContext(svg + `
function must(cond, label) {
  if (!cond) throw new Error(label || "assertion failed");
}
const merge = { type: "merge", x: 0, y: 100 };
const conns = [
  { targetId: 9, sourceNode: { type: "step", x: 0, y: 0 }, targetNode: merge },
  { targetId: 9, sourceNode: { type: "step", x: 20, y: 180 }, targetNode: merge },
  { targetId: 9, sourceNode: { type: "step", x: 0, y: 40 }, targetNode: merge }
];
assignInSlots(conns);
const tops = conns.filter(function (conn) { return conn.inSide === "top"; });
const bottom = conns.filter(function (conn) { return conn.inSide === "bottom"; });
must(tops.length === 2, "lines from above still enter the top edge");
must(bottom.length === 1, "a line from below enters the bottom edge");
must(tops[0].inCount === 2 && tops[0].inIndex !== tops[1].inIndex, "top landings use different slots");
const xs = tops.map(function (conn) { return connectionEnd(conn.targetNode, conn).x; });
must(xs[0] !== xs[1], "many incoming lines do not share one point: " + xs.join(","));
const bend = connectionEnd(bottom[0].targetNode, bottom[0]);
must(bend.side === "bottom" && bend.y === merge.y + NODE_H, "the lower line meets the bottom edge");
const alone = { targetId: 3, sourceNode: { type: "step", x: 0, y: 0 }, targetNode: { type: "end", x: 40, y: 10 } };
assignInSlots([alone]);
const single = connectionEnd(alone.targetNode, alone);
must(alone.inSide === "top" && single.x === alone.targetNode.x + NODE_W / 2, "one incoming line stays centered");
must(connectionSide({ type: "step", x: 0, y: 400 }, { type: "step", x: 10, y: 10 }) === "left", "ordinary steps keep the left edge");
`, svgContext);
}
main().catch(function (err) {
  console.error(err && err.stack ? err.stack : err);
  process.exit(1);
});
"""
        result = subprocess.run(
            ["node", "-e", script],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)

    def test_canvas_behaviors_stay_in_the_landed_files(self):
        editor = (ROOT / "static" / "js" / "editor.js").read_text(encoding="utf-8")
        graph = (ROOT / "static" / "js" / "graph-view.js").read_text(encoding="utf-8")
        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        css = (ROOT / "static" / "css" / "style.css").read_text(encoding="utf-8")

        self.assertIn("let middlePan = null", editor)
        self.assertIn("evt.button === 1", editor)
        self.assertIn("function startEdgePan()", editor)
        self.assertIn("function edgePanTick(", editor)
        refresh = graph.split("function gvRefresh()", 1)[1].split("function gvScheduleRefresh()", 1)[0]
        self.assertNotIn("gvExit()", refresh)
        self.assertIn("moved < 4", graph)
        self.assertIn('setStatus("已取消高亮")', graph)
        self.assertIn('id="related-action-input"', html)
        self.assertIn('value="home"', html)
        self.assertIn("拖线到边上 = 自动平移", html)
        self.assertIn("#related-action-input", css)
        self.assertIn(".combo-list", css)
