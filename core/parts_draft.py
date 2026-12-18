"""按外置规则包和器件库给流程图打底要料。

物料编码只从当前器件库查出。规则没覆盖、缺参数、疑似画岔，都进 pending_decisions，不中断。
"""

from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path
from typing import Any, Optional

from core.parts_library import Library, load_library
from core.schema import count_linked_executor_io, heater_unit_count_of, unit_power_w_of

DEFAULT_RULES_PATH = Path(__file__).with_name("parts_rules.default.json")
CYLINDER_SHORT = re.compile(r"[A-Z]{2,}\d+×\d+(?:-[A-Z0-9]+)?")
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def load_rules(path: Optional[str | Path] = None) -> dict[str, Any]:
    rules_path = Path(path) if path else DEFAULT_RULES_PATH
    payload = json.loads(rules_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("规则包必须是 JSON 对象")
    return payload


def nodes_of(flow: Any) -> list[dict[str, Any]]:
    if isinstance(flow, list):
        return [node for node in flow if isinstance(node, dict)]
    if isinstance(flow, dict) and isinstance(flow.get("nodes"), list):
        return [node for node in flow["nodes"] if isinstance(node, dict)]
    return []


def _executors(node: dict[str, Any]) -> list[dict[str, Any]]:
    raw = node.get("executors")
    if isinstance(raw, list) and raw:
        return [item for item in raw if isinstance(item, dict)]
    one = node.get("executor")
    if isinstance(one, dict) and one.get("type"):
        return [one]
    return []


def _detections(node: dict[str, Any]) -> list[dict[str, Any]]:
    raw = node.get("detections")
    if isinstance(raw, list) and raw:
        return [item for item in raw if isinstance(item, dict)]
    one = node.get("detection")
    if isinstance(one, dict) and one.get("type"):
        return [one]
    return []


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _spec(executor: dict[str, Any]) -> dict[str, Any]:
    spec = executor.get("spec")
    return spec if isinstance(spec, dict) else {}


def _pending(pid: str, kind: str, reason: str, question: str, node_id: Any = None, element: Any = None) -> dict[str, Any]:
    item = {
        "id": pid,
        "kind": kind,
        "node_id": node_id,
        "element": element or {},
        "reason": reason,
        "question": question,
    }
    return item


def _groups(nodes: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    by_id: dict[int, dict[str, Any]] = {}
    for node in nodes:
        node_id = node.get("node_id")
        if isinstance(node_id, int):
            by_id[node_id] = node
    parent = {node_id: node_id for node_id in by_id}

    def find(node_id: int) -> int:
        while parent[node_id] != node_id:
            parent[node_id] = parent[parent[node_id]]
            node_id = parent[node_id]
        return node_id

    def union(left: int, right: int) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    for node_id, node in by_id.items():
        flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
        related = flow.get("related_action_id")
        if isinstance(related, int) and related in by_id and related != node_id:
            union(node_id, related)
    grouped: dict[int, list[dict[str, Any]]] = {}
    for node_id, node in by_id.items():
        grouped.setdefault(find(node_id), []).append(node)
    return list(grouped.values())


def _root(group: list[dict[str, Any]]) -> dict[str, Any]:
    ids = {node.get("node_id") for node in group}
    roots = []
    for node in group:
        flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
        related = flow.get("related_action_id")
        if not isinstance(related, int) or related not in ids:
            roots.append(node)
    pool = roots or group
    return min(pool, key=lambda node: node.get("node_id") if isinstance(node.get("node_id"), int) else 0)


def _matches(part: Any, query: dict[str, Any]) -> bool:
    if not query:
        return False
    model = part.model
    name = part.name
    spec_type = part.spec("类型")
    brand = part.spec("品牌")
    output = part.spec("输出")
    if query.get("model_contains") and query["model_contains"] not in model:
        return False
    if query.get("model_contains_also") and query["model_contains_also"] not in model:
        return False
    for word in query.get("model_not_contains") or []:
        if word and word in model:
            return False
    if query.get("name_contains") and query["name_contains"] not in name:
        return False
    if query.get("type_contains") and query["type_contains"] not in spec_type:
        return False
    if query.get("brand_contains") and query["brand_contains"] not in brand and query["brand_contains"] not in name:
        return False
    if query.get("output_contains") and query["output_contains"] not in output and query["output_contains"] not in model:
        return False
    return True


def _find(library: Library, query: dict[str, Any]) -> list[Any]:
    return [part for part in library.parts if _matches(part, query)]


def _range_upper(part: Any) -> float:
    nums = [float(item) for item in NUMBER_RE.findall(part.spec("检测距离"))]
    return max(nums) if nums else 0.0


def _first_number(text: str) -> Optional[float]:
    match = NUMBER_RE.search(text or "")
    return float(match.group(0)) if match else None


def _watts(part: Any) -> float:
    value = _first_number(part.spec("功率"))
    return value or 0.0


def _capacity_va(part: Any) -> float:
    value = _first_number(part.spec("容量"))
    return value or 0.0


def _plc_points(part: Any) -> tuple[int, int]:
    text = part.spec("点数")
    both = re.search(r"(\d+)\s*入\s*/\s*(\d+)\s*出", text)
    if both:
        return int(both.group(1)), int(both.group(2))
    return 0, 0


def _apply_resolutions(nodes: list[dict[str, Any]], resolutions: list[dict[str, Any]]) -> dict[str, Any]:
    answers: dict[str, Any] = {"plc_brand": None, "parts": {}, "powers": {}, "dismissed": set()}
    groups = _groups(nodes)
    by_id = {node.get("node_id"): node for node in nodes if isinstance(node.get("node_id"), int)}

    def group_of(node_id: int) -> list[dict[str, Any]]:
        for group in groups:
            if any(node.get("node_id") == node_id for node in group):
                return group
        return []

    for item in resolutions:
        if not isinstance(item, dict):
            continue
        kind = item.get("kind")
        if kind == "plc_brand" and _text(item.get("value")):
            answers["plc_brand"] = _text(item.get("value"))
            continue
        if kind in ("break_only", "set_spec"):
            node_id = item.get("node_id")
            if not isinstance(node_id, int) or node_id not in by_id:
                continue
            key = "break_only" if kind == "break_only" else _text(item.get("key"))
            value = True if kind == "break_only" else item.get("value")
            if not key:
                continue
            targets = group_of(node_id) if item.get("apply_to_linked", True) else [by_id[node_id]]
            for node in targets:
                for executor in _executors(node):
                    spec = executor.setdefault("spec", {})
                    if not isinstance(spec, dict):
                        spec = {}
                        executor["spec"] = spec
                    spec[key] = value
                    if key == "break_only" and value is True:
                        spec["vacuum_break"] = True
            continue
        if kind == "set_power" and isinstance(item.get("node_id"), int):
            answers["powers"][item["node_id"]] = item.get("value")
            continue
        if kind == "use_part" and _text(item.get("code")):
            answers["parts"][item.get("pending_id") or item.get("id")] = {
                "code": _text(item.get("code")),
                "qty": item.get("qty", 1),
            }
            continue
        if kind == "dismiss":
            answers["dismissed"].add(item.get("pending_id") or item.get("id"))
    return answers


def _project_brand(flow: Any) -> str:
    if not isinstance(flow, dict):
        return ""
    project = flow.get("project") if isinstance(flow.get("project"), dict) else {}
    for key in ("plc_brand", "plcBrand"):
        if _text(project.get(key)):
            return _text(project.get(key))
        if _text(flow.get(key)):
            return _text(flow.get(key))
    plc = project.get("plc") if isinstance(project.get("plc"), dict) else {}
    return _text(plc.get("brand"))


def _series_of(model: str, series_rules: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    upper = model.upper()
    ranked: list[tuple[int, dict[str, Any], str]] = []
    for rule in series_rules:
        for name in rule.get("names") or []:
            ranked.append((len(name), rule, name.upper()))
    ranked.sort(key=lambda item: item[0], reverse=True)
    for _length, rule, name in ranked:
        if re.search(rf"(?<![A-Z]){re.escape(name)}(?![A-Z])", upper):
            return rule
    return None


def _bore_of(model: str, series_name: str) -> Optional[int]:
    match = re.search(rf"{re.escape(series_name)}\s*(\d+)", model, re.IGNORECASE)
    return int(match.group(1)) if match else None


def _servo_watts(model: str, token_map: dict[str, Any]) -> Optional[float]:
    upper = model.upper()
    tokens = sorted(token_map, key=len, reverse=True)
    for token in tokens:
        if token.upper() in upper:
            try:
                return float(token_map[token])
            except (TypeError, ValueError):
                return None
    return None


def _pick_band(bands: list[dict[str, Any]], current: float) -> Optional[dict[str, Any]]:
    for band in bands:
        try:
            if current <= float(band.get("max_a")):
                return band
        except (TypeError, ValueError):
            continue
    return None


class Draft:
    def __init__(self, library: Library, rules: dict[str, Any]):
        self.library = library
        self.rules = rules
        self.pending: list[dict[str, Any]] = []
        self.lines: dict[str, dict[str, Any]] = {}
        self.order: list[str] = []
        self._adding_required = False
        self._accessory_notes: set[str] = set()

    def add_pending(self, item: dict[str, Any], answers: dict[str, Any]) -> None:
        if item["id"] in answers["dismissed"]:
            return
        chosen = answers["parts"].get(item["id"])
        if chosen:
            part = self.library.get(chosen["code"])
            qty = chosen.get("qty")
            if part is not None and isinstance(qty, int) and not isinstance(qty, bool) and qty >= 1:
                self.add_part(part, qty, "resolved_part", "控制", "决策补丁确认的物料", [item.get("node_id")])
                return
            item = dict(item)
            item["reason"] = item["reason"] + "；决策补丁里的编码不在当前器件库，仍待判断"
        self.pending.append(item)

    def add_part(
        self,
        part: Any,
        qty: int,
        role: str,
        category: str,
        reason: str,
        sources: Optional[list[Any]] = None,
        estimate_mark: str = "",
        accumulate: bool = True,
    ) -> None:
        if qty < 1:
            return
        existing = self.lines.get(part.code)
        if existing is None:
            self.lines[part.code] = {
                "category": category,
                "role": role,
                "code": part.code,
                "name": part.name,
                "model": part.model,
                "qty": qty,
                "status": "已定",
                "reason": reason,
                "estimate": bool(estimate_mark),
                "estimate_mark": estimate_mark,
                "sources": [f"#{item}" for item in (sources or []) if item is not None],
            }
            self.order.append(part.code)
        elif accumulate:
            existing["qty"] += qty
            for item in sources or []:
                mark = f"#{item}"
                if item is not None and mark not in existing["sources"]:
                    existing["sources"].append(mark)
        else:
            existing["qty"] = max(existing["qty"], qty)
        if not self._adding_required:
            self._add_required(part, self.lines[part.code]["qty"], self.lines[part.code]["category"])

    def _add_required(self, part: Any, qty: int, category: str) -> None:
        self._adding_required = True
        try:
            for group in part.accessories:
                if group.tag != "必选" or group.alternative or len(group.codes) != 1:
                    continue
                accessory = self.library.get(group.codes[0])
                note_id = f"missing-accessory-{part.code}-{group.codes[0]}"
                if accessory is None:
                    if note_id not in self._accessory_notes:
                        self._accessory_notes.add(note_id)
                        self.pending.append(_pending(
                            note_id,
                            "missing_accessory",
                            f"{part.model} 的必选配套 {group.codes[0]} 不在当前器件库",
                            "请确认配套件编码，或补进器件库后再打底",
                            element={"code": part.code, "accessory": group.codes[0]},
                        ))
                    continue
                role = "module_cable" if "模组线" in accessory.name or "配线" in accessory.name else f"{part.code}-accessory"
                if "底座" in accessory.name or "继电器座" in accessory.name:
                    role = "relay_2co_base" if "2CO" in accessory.spec("触点") or "2CO" in accessory.model else "relay_1co_base"
                self.add_part(
                    accessory,
                    qty,
                    role,
                    category,
                    f"{part.name} 的库内必选配套",
                    accumulate=False,
                )
        finally:
            self._adding_required = False

    def pick(self, query: dict[str, Any], pending_id: str, reason: str, question: str, answers: dict[str, Any], node_id: Any = None) -> Optional[Any]:
        found = _find(self.library, query)
        if len(found) == 1:
            return found[0]
        if not found:
            self.add_pending(_pending(pending_id, "library_miss", reason, question, node_id, {"query": query}), answers)
            return None
        self.add_pending(_pending(
            pending_id,
            "multiple_candidates",
            reason + "；库里有多个候选",
            question,
            node_id,
            {"candidates": [{"code": part.code, "model": part.model} for part in found]},
        ), answers)
        return None


def draft_parts(
    flow: Any,
    library: Library,
    rules: Optional[dict[str, Any]] = None,
    resolutions: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    rules = rules or load_rules()
    nodes = copy.deepcopy(nodes_of(flow))
    resolution_list = resolutions if isinstance(resolutions, list) else []
    answers = _apply_resolutions(nodes, resolution_list)
    brand = answers["plc_brand"] or _project_brand(flow)
    draft = Draft(library, rules)
    io = count_linked_executor_io(nodes)

    groups = _groups(nodes)
    cylinders: list[dict[str, Any]] = []
    servos: list[dict[str, Any]] = []
    valves: list[str] = []
    motors = 0

    known_exec = set(rules.get("known_executor_types") or [])
    known_det = set(rules.get("known_detection_types") or [])
    break_words = rules.get("suspicious_break_words") or []

    for group in groups:
        root = _root(group)
        executors = []
        for node in group:
            executors.extend(_executors(node))
        if not executors:
            continue
        types = {_text(item.get("type")) for item in executors if _text(item.get("type"))}
        root_type = _text((_executors(root) or executors)[0].get("type"))
        if root_type and root_type not in known_exec:
            draft.add_pending(_pending(
                f"unknown-exec-{root.get('node_id')}",
                "unknown_element",
                f"执行器类型 {root_type} 不在规则包覆盖范围内",
                "请确认这类元件是否进电气要料，以及用哪一个库内编码",
                root.get("node_id"),
                {"type": root_type, "name": _text(root.get("name")), "model": _text((_executors(root) or [{}])[0].get("model"))},
            ), answers)
        if root_type == "cylinder" or "cylinder" in types:
            model = ""
            for executor in executors:
                if _text(executor.get("model")):
                    model = _text(executor.get("model"))
                    break
            cylinders.append({"node_id": root.get("node_id"), "model": model, "name": _text(root.get("name"))})
        if root_type == "servo" or "servo" in types:
            model = ""
            brake = False
            for executor in executors:
                if _text(executor.get("model")) and not model:
                    model = _text(executor.get("model"))
                if _spec(executor).get("has_brake") is True:
                    brake = True
            power = answers["powers"].get(root.get("node_id"))
            if power is None:
                power = _servo_watts(model, rules.get("servo_power_w") or {})
            servos.append({"node_id": root.get("node_id"), "model": model, "power_w": power, "brake": brake})
            if power is None:
                draft.add_pending(_pending(
                    f"servo-power-{root.get('node_id')}",
                    "missing_power",
                    f"伺服 {model or '未写型号'} 读不出功率",
                    "请确认这台伺服的功率（W），以便选伺服变压器和总空开",
                    root.get("node_id"),
                    {"type": "servo", "model": model},
                ), answers)
        if root_type == "vacuum" or "vacuum" in types:
            labels = " ".join(
                [_text(node.get("name")) for node in group]
                + [_text(executor.get("device_name")) for executor in executors]
            )
            is_break = any(word in labels for word in break_words)
            all_break_only = all(_spec(executor).get("break_only") is True for executor in executors)
            if is_break:
                valves.append("通大气阀")
            else:
                valves.append("真空阀")
            if is_break and not all_break_only:
                draft.add_pending(_pending(
                    f"break-only-{root.get('node_id')}",
                    "break_only",
                    "步骤名或器件名是通大气/破真空，但没有整台勾选单独破真空 break_only",
                    "是否按单独破真空阀处理，并勾选 break_only？",
                    root.get("node_id"),
                    {"type": "vacuum", "name": _text(root.get("name")), "device_name": _text((_executors(root) or [{}])[0].get("device_name"))},
                ), answers)
        if root_type in ("motor", "vfd") or types & {"motor", "vfd"}:
            motors += 1
            power = answers["powers"].get(root.get("node_id"))
            executor = (_executors(root) or executors)[0]
            params = executor.get("parameters") if isinstance(executor.get("parameters"), dict) else {}
            if power is None:
                power = params.get("power_w") or _spec(executor).get("power_w")
            if not isinstance(power, (int, float)) or isinstance(power, bool) or power <= 0:
                draft.add_pending(_pending(
                    f"motor-power-{root.get('node_id')}",
                    "missing_power",
                    "三相电机或变频器缺少功率",
                    "请补这台电机的功率（W），再确认接触器和热继电器",
                    root.get("node_id"),
                    {"type": root_type, "model": _text(executor.get("model"))},
                ), answers)
            else:
                draft.add_pending(_pending(
                    f"motor-circuit-{root.get('node_id')}",
                    "motor_circuit",
                    f"电机功率 {power}W 已读到，但接触器与热继电器档位要按电流确认",
                    "请确认这台电机的接触器、热继电器和底座",
                    root.get("node_id"),
                    {"type": root_type, "power_w": power},
                ), answers)

    # 检测
    photos = 0
    heater_units = 0
    heater_power = 0.0
    temp_nodes = 0
    pressure_pos = False
    pressure_neg = False
    for node in nodes:
        for detection in _detections(node):
            kind = _text(detection.get("type"))
            if not kind:
                continue
            if kind == "磁性开关":
                continue
            if kind == "压力":
                sign = _text(detection.get("pressure_sign"))
                if sign == "负压":
                    pressure_neg = True
                else:
                    pressure_pos = True
                continue
            if kind == "光电传感器":
                method = _text(detection.get("photo_method")) or _text((rules.get("photo") or {}).get("default_method"))
                method_rule = ((rules.get("photo") or {}).get("methods") or {}).get(method)
                if not method_rule:
                    draft.add_pending(_pending(
                        f"photo-method-{node.get('node_id')}",
                        "unknown_element",
                        f"光电检测方式 {method or '空'} 不在规则包里",
                        "请确认这只光电的检测方式和库内型号",
                        node.get("node_id"),
                        {"type": kind, "photo_method": method},
                    ), answers)
                    continue
                found = _find(draft.library, method_rule)
                if method_rule.get("pick") == "max_range" and found:
                    best = max(_range_upper(part) for part in found)
                    found = [part for part in found if _range_upper(part) == best]
                if len(found) != 1:
                    draft.add_pending(_pending(
                        f"photo-pick-{node.get('node_id')}",
                        "library_miss" if not found else "multiple_candidates",
                        "漫反射光电在当前器件库里不能唯一选定",
                        "请指定这只光电的库内编码",
                        node.get("node_id"),
                        {"type": kind, "candidates": [part.code for part in found]},
                    ), answers)
                    continue
                part = found[0]
                distance = _first_number(_text(detection.get("detect_distance")))
                upper = _range_upper(part)
                if distance and upper and distance > upper:
                    draft.add_pending(_pending(
                        f"photo-range-{node.get('node_id')}",
                        "range",
                        f"检测距离 {distance} 超出 {part.model} 的量程",
                        "请确认是否改选更大量程的光电",
                        node.get("node_id"),
                        {"type": kind, "detect_distance": distance, "model": part.model},
                    ), answers)
                draft.add_part(part, 1, "photo", "检测", f"#{node.get('node_id')} 光电，按量程最大的 NPN 漫反射", [node.get("node_id")])
                photos += 1
                continue
            if kind == "温度":
                sensor = _text(detection.get("temp_sensor_kind")) or _text((rules.get("heating") or {}).get("default_sensor"))
                if sensor and sensor != (rules.get("heating") or {}).get("default_sensor", "K"):
                    draft.add_pending(_pending(
                        f"temp-kind-{node.get('node_id')}",
                        "unknown_element",
                        f"温度传感器种类是 {sensor}，规则包默认只配 K 型热电偶",
                        "请确认热电偶或热电阻的库内型号",
                        node.get("node_id"),
                        {"type": kind, "temp_sensor_kind": sensor},
                    ), answers)
                    continue
                units = heater_unit_count_of(detection)
                power = float(unit_power_w_of(detection))
                heater_units += units
                heater_power += units * power
                temp_nodes += 1
                continue
            if kind not in known_det:
                draft.add_pending(_pending(
                    f"unknown-det-{node.get('node_id')}-{kind}",
                    "unknown_element",
                    f"检测类型 {kind} 不在规则包覆盖范围内",
                    "请确认这类检测是否进电气要料，以及用哪一个库内编码",
                    node.get("node_id"),
                    {"type": kind, "name": _text(node.get("name"))},
                ), answers)

    # 磁性开关
    switch_rule = rules.get("magnetic_switch") or {}
    brackets = 0
    for cylinder in cylinders:
        model = cylinder["model"]
        if not model:
            draft.add_pending(_pending(
                f"cylinder-model-{cylinder['node_id']}",
                "missing_model",
                "气缸没有型号，配不出磁性开关",
                "请补气缸型号，再按对照关系选两线磁性开关",
                cylinder["node_id"],
                {"type": "cylinder"},
            ), answers)
            continue
        series = _series_of(model, switch_rule.get("series") or [])
        if series is None:
            draft.add_pending(_pending(
                f"cylinder-series-{cylinder['node_id']}",
                "unknown_element",
                f"气缸型号 {model} 不在规则包的槽型对照里",
                "请按气缸磁性开关对照表确认开关和安装码，不要另编型号",
                cylinder["node_id"],
                {"type": "cylinder", "model": model},
            ), answers)
            continue
        query = {"model_contains": series.get("model_contains"), "type_contains": "两线"}
        found = [part for part in _find(draft.library, {"model_contains": series.get("model_contains")}) if "两线" in part.spec("类型") or "两线" in part.spec("输出")]
        found = [part for part in found if not any(word in part.model for word in switch_rule.get("reject_model_contains") or [])]
        if len(found) != 1:
            draft.add_pending(_pending(
                f"switch-pick-{cylinder['node_id']}",
                "library_miss" if not found else "multiple_candidates",
                f"气缸 {model} 的两线磁性开关不能唯一选定",
                "请指定库内两线磁性开关编码",
                cylinder["node_id"],
                {"model": model, "candidates": [part.code for part in found]},
            ), answers)
            continue
        qty = int(switch_rule.get("switches_per_cylinder") or 2)
        draft.add_part(found[0], qty, "magnetic_switch", "检测", f"#{cylinder['node_id']} 气缸两端各 1 只两线磁性开关", [cylinder["node_id"]])
        bore = None
        for name in series.get("names") or []:
            bore = _bore_of(model, name)
            if bore:
                break
        if bore in (series.get("bracket_bores") or []):
            bracket_query = {"model_contains": series.get("bracket_model_contains")}
            bracket = draft.pick(bracket_query, f"bracket-{cylinder['node_id']}", "该缸型需要磁性开关安装码", "请确认安装码编码", answers, cylinder["node_id"])
            if bracket is not None:
                draft.add_part(bracket, qty, "switch_bracket", "检测", f"#{cylinder['node_id']} 缸型需要安装码", [cylinder["node_id"]])
                brackets += qty

    # 加热
    heating = rules.get("heating") or {}
    if heater_units:
        rod_rule = None
        for item in heating.get("rods") or []:
            if float(item.get("power_w") or 0) == float(unit_power_w_of({"unit_power_w": heater_power / heater_units if heater_units else 600})):
                # 每套功率按各检测自己的单根功率；多套功率不同时下面再核
                rod_rule = item
        # 用第一套的单根功率不够稳。重新按检测收集。
        powers = set()
        for node in nodes:
            for detection in _detections(node):
                if _text(detection.get("type")) == "温度":
                    powers.add(float(unit_power_w_of(detection)))
        if len(powers) != 1:
            draft.add_pending(_pending(
                "heater-power-mixed",
                "multiple_candidates",
                "加热棒单根功率不一致",
                "请确认每套加热棒的功率和型号",
                element={"powers": sorted(powers)},
            ), answers)
        else:
            power = next(iter(powers))
            rod_rule = next((item for item in heating.get("rods") or [] if float(item.get("power_w") or 0) == power), None)
            if rod_rule is None:
                draft.add_pending(_pending(
                    "heater-rod-power",
                    "library_miss",
                    f"加热棒单根功率 {power}W 没有对应的默认型号",
                    "请指定加热棒的库内编码",
                    element={"power_w": power},
                ), answers)
            else:
                pairs = (
                    ("temp_controller", heating.get("controller"), "加热", "每套加热 1 个温控表"),
                    ("temp_cover", heating.get("cover"), "加热", "温控表配套端子盖"),
                    ("ssr", heating.get("ssr"), "加热", "每套加热 1 个固态继电器"),
                    ("thermocouple", heating.get("thermocouple"), "加热", "默认 0.5m K 型热电偶，数量等于加热单元"),
                    ("heater_rod", rod_rule, "加热", "加热棒默认功率，数量等于加热单元"),
                )
                for role, query, category, reason in pairs:
                    part = draft.pick(query or {}, f"heat-{role}", f"加热配套 {role} 在库中不能唯一选定", "请指定库内编码", answers)
                    if part is not None:
                        draft.add_part(part, heater_units, role, category, reason)
                relay = draft.pick(heating.get("overtemp_relay") or {}, "heat-relay", "过温保护继电器不能唯一选定", "请指定 1CO 继电器编码", answers)
                if relay is not None:
                    draft.add_part(relay, int(heating.get("overtemp_relay_qty") or 1), "relay_1co", "加热", "过温保护用 1CO，加热防干烧由它物理断开加热回路")

    # PLC / 触摸屏 / 模组
    plc_rules = rules.get("plc") or {}
    plc_part = None
    if not brand and plc_rules.get("ask_when_missing"):
        draft.add_pending(_pending(
            "plc-brand",
            "plc_brand",
            "流程图没有写 PLC 品牌",
            "请确认 PLC 品牌，再按点数选型",
            element={"di": io.get("di"), "do": io.get("do")},
        ), answers)
    elif brand:
        brand_rule = (plc_rules.get("brands") or {}).get(brand)
        if not brand_rule:
            draft.add_pending(_pending(
                "plc-brand-unknown",
                "plc_brand",
                f"规则包没有品牌 {brand} 的 PLC 选型",
                "请确认品牌，或换一份含该品牌的规则包",
                element={"brand": brand},
            ), answers)
        else:
            candidates = []
            for part in _find(draft.library, brand_rule):
                di_cap, do_cap = _plc_points(part)
                if di_cap >= int(io.get("di") or 0) and do_cap >= int(io.get("do") or 0):
                    candidates.append((di_cap + do_cap, part))
            if not candidates:
                draft.add_pending(_pending(
                    "plc-points",
                    "library_miss",
                    f"{brand} 主机里没有同时满足 DI {io.get('di')}、DO {io.get('do')} 的型号",
                    "请确认是否加扩展模块，或改选点数更大的主机",
                    element={"brand": brand, "di": io.get("di"), "do": io.get("do")},
                ), answers)
            else:
                candidates.sort(key=lambda item: item[0])
                plc_part = candidates[0][1]
                draft.add_part(plc_part, 1, "plc", "控制", f"DI {io.get('di')}、DO {io.get('do')}，选点数够用的最小主机")
        hmi_rule = (rules.get("hmi") or {}).get(brand)
        if hmi_rule:
            hmi = draft.pick(hmi_rule, "hmi", f"{brand} 触摸屏不能唯一选定", "请确认触摸屏编码", answers)
            if hmi is not None:
                draft.add_part(hmi, 1, "hmi", "控制", "设备默认必配触摸屏，品牌跟 PLC")
        elif brand:
            draft.add_pending(_pending("hmi-brand", "plc_brand", f"规则包没有 {brand} 的触摸屏默认款", "请确认触摸屏型号", element={"brand": brand}), answers)

    ordinary_do = max(int(io.get("do") or 0) - int(io.get("hs_do") or 0), 0)
    module_rule = rules.get("relay_module") or {}
    if plc_part is not None and ordinary_do > 0:
        polarity = "NPN" if "NPN" in (plc_part.spec("输出") + plc_part.model + plc_part.notes) else ("PNP" if "PNP" in plc_part.spec("输出") else "")
        table = module_rule.get("npn_by_points") if polarity == "NPN" else module_rule.get("pnp_by_points") if polarity == "PNP" else None
        if not table:
            draft.add_pending(_pending("module-polarity", "plc_brand", "PLC 输出极性读不出 NPN 或 PNP", "请确认继电器模组用 NS 还是 PS", element={"code": plc_part.code}), answers)
        else:
            chosen_points = None
            for points in module_rule.get("point_steps") or []:
                if ordinary_do <= int(points):
                    chosen_points = str(points)
                    break
            model_key = (table or {}).get(chosen_points or "")
            if not model_key:
                draft.add_pending(_pending("module-points", "library_miss", f"普通输出 {ordinary_do} 点超出规则包里的模组档", "请确认继电器模组点数", element={"ordinary_do": ordinary_do}), answers)
            else:
                module = draft.pick({"model_contains": model_key, "type_contains": "继电器模组"}, "relay-module", "继电器模组不能唯一选定", "请指定模组编码", answers)
                if module is not None:
                    draft.add_part(module, 1, "relay_module", "控制", f"普通输出 {ordinary_do} 个，{polarity}，{chosen_points} 点模组；模组线按库内必选配套带出")

    # 伺服变压器与刹车
    servo_w = 0.0
    servo_power_ok = True
    for servo in servos:
        if servo["power_w"] is None:
            servo_power_ok = False
        else:
            servo_w += float(servo["power_w"])
        if servo["brake"]:
            relay = draft.pick(rules.get("brake_relay") or {}, f"brake-{servo['node_id']}", "伺服刹车继电器不能唯一选定", "请指定 2CO 继电器编码", answers, servo["node_id"])
            if relay is not None:
                draft.add_part(relay, 1, "relay_2co", "控制", f"#{servo['node_id']} 伺服带刹车，配 2CO", [servo["node_id"]])
    if servos and servo_power_ok:
        need = servo_w * float((rules.get("servo_transformer") or {}).get("factor") or 1.3)
        trans_rule = rules.get("servo_transformer") or {}
        found = [
            part for part in _find(draft.library, {"type_contains": trans_rule.get("type_contains") or "伺服变压器"})
            if (trans_rule.get("prefer_model_contains") or "") in part.model and _capacity_va(part) >= need
        ]
        if not found:
            draft.add_pending(_pending("servo-transformer", "library_miss", f"伺服总功率 {servo_w}W × 系数后需要 {need:.0f}VA，库里没有够用的伺服变压器", "请确认伺服变压器型号", element={"need_va": need}), answers)
        else:
            found.sort(key=_capacity_va)
            smallest = _capacity_va(found[0])
            same = [part for part in found if _capacity_va(part) == smallest]
            if len(same) != 1:
                draft.add_pending(_pending("servo-transformer-tie", "multiple_candidates", "够用的最小伺服变压器不止一只", "请指定编码", element={"candidates": [part.code for part in same]}), answers)
            else:
                draft.add_part(same[0], 1, "servo_transformer", "电源", f"有伺服必选变压器。总功率 {servo_w:g}W × {trans_rule.get('factor')} ≈ {need:.0f}VA")

    # 固定电源套件。电流按伺服、加热、开关电源、触摸屏、照明合计。
    power_rules = rules.get("power") or {}
    fixed_specs = (
        ("filter", power_rules.get("filter"), "电源", "单相滤波器优先端子台型"),
        ("power_supply", power_rules.get("power_supply"), "电源", "开关电源先按规则包默认功率"),
        ("socket", power_rules.get("socket"), "电源", "柜内插座默认 3 孔"),
        ("phase_relay", power_rules.get("phase_relay"), "电源", "固定电源套件：相序保护"),
        ("control_breaker", power_rules.get("control_breaker"), "电源", "固定电源套件：控制回路 1P 空开"),
        ("fuse_holder", power_rules.get("fuse_holder"), "电源", "只在 220V 控制电路引出加 1 座，加热棒回路不加"),
        ("fuse_core", power_rules.get("fuse_core"), "电源", "只在 220V 控制电路引出加 1 芯"),
        ("light", power_rules.get("light"), "其他固定件", "固定电源套件：柜内照明"),
        ("estop", power_rules.get("estop"), "其他固定件", "图里没画急停也按规则固定要进"),
    )
    picked: dict[str, Any] = {}
    for role, query, category, reason in fixed_specs:
        if not query:
            continue
        part = draft.pick(query, f"fixed-{role}", f"固定件 {role} 在库中不能唯一选定", "请指定库内编码", answers)
        if part is not None:
            picked[role] = part
            draft.add_part(part, 1, role, category, reason)

    load_w = servo_w + heater_power
    for role in ("power_supply", "hmi", "light"):
        line_part = picked.get(role)
        if role == "hmi":
            hmi_line = next((draft.lines[code] for code in draft.order if draft.lines[code]["role"] == "hmi"), None)
            if hmi_line:
                line_part = draft.library.get(hmi_line["code"])
        if line_part is not None:
            load_w += _watts(line_part)
    voltage = float(power_rules.get("voltage_ll") or 380)
    current = load_w / (math.sqrt(3) * voltage) if voltage else 0.0
    sa_band = _pick_band(power_rules.get("sa_bands") or [], current)
    breaker_band = _pick_band(power_rules.get("main_breaker_bands") or [], current)
    if sa_band:
        sa = draft.pick({"model_contains": sa_band.get("model_contains")}, "sa", "转换开关不能唯一选定", "请指定 SA 编码", answers)
        if sa is not None:
            draft.add_part(sa, 1, "sa", "电源", f"默认天得电门开关。整机约 {load_w:.0f}W，三相约 {current:.1f}A")
    else:
        draft.add_pending(_pending("sa-band", "library_miss", f"总电流约 {current:.1f}A，超出规则包里的转换开关档", "请确认转换开关电流档", element={"current_a": current}), answers)
    if breaker_band:
        breaker = draft.pick({"model_contains": breaker_band.get("model_contains")}, "main-breaker", "总空开不能唯一选定", "请指定总空开编码", answers)
        if breaker is not None:
            draft.add_part(breaker, 1, "main_breaker", "电源", f"总电源空开按现有功率，三相约 {current:.1f}A")
    else:
        draft.add_pending(_pending("breaker-band", "library_miss", f"总电流约 {current:.1f}A，超出规则包里的总空开档", "请确认总空开电流档", element={"current_a": current}), answers)
    contactors = []
    for part in draft.library.parts:
        if (power_rules.get("contactor_type_contains") or "交流接触器") not in part.spec("类型"):
            continue
        rated = _first_number(part.spec(power_rules.get("contactor_current_spec") or "AC-3 额定电流"))
        if rated is not None and rated >= current:
            contactors.append((rated, part))
    if not contactors:
        draft.add_pending(_pending("contactor", "library_miss", "没有额定电流够用的主接触器", "请确认主接触器型号", element={"current_a": current}), answers)
    else:
        contactors.sort(key=lambda item: item[0])
        best = contactors[0][0]
        same = [part for rated, part in contactors if rated == best]
        if len(same) != 1:
            draft.add_pending(_pending("contactor-tie", "multiple_candidates", "主接触器有多个同档候选", "请指定编码", element={"candidates": [part.code for part in same]}), answers)
        else:
            draft.add_part(same[0], 1, "contactor", "电源", f"主交流接触器按现有功率，约 {current:.1f}A")

    # 端子排
    terminal_rule = rules.get("terminal") or {}
    if terminal_rule:
        terminal = draft.pick(
            {
                "model_contains": terminal_rule.get("model_contains"),
                "model_not_contains": terminal_rule.get("model_not_contains") or [],
                "type_contains": terminal_rule.get("type_contains"),
            },
            "terminal",
            "端子排不能唯一选定",
            "请指定端子排编码",
            answers,
        )
        if terminal is not None:
            di = int(io.get("di") or 0)
            do = int(io.get("do") or 0)
            factor = float(terminal_rule.get("factor") or 1.5)
            step = int(terminal_rule.get("round_to") or 10)
            qty = int(math.ceil(((di + do) * factor) / step) * step) if step else di + do
            mark = terminal_rule.get("estimate_mark") or "初估·待画图反推"
            draft.add_part(
                terminal,
                max(qty, 1),
                "terminal",
                "其他固定件",
                f"按外部接线约 {di} 个输入 + {do} 个输出 + 公共线/电源线初估 {qty} 片。{mark}",
                estimate_mark=mark,
            )

    # 加料
    feeder = False
    for node in nodes:
        blob = _text(node.get("name")) + " " + " ".join(_text(item.get("type")) for item in _executors(node))
        if "加料" in blob or "vibrator" in blob or "振动" in blob:
            feeder = True
    if feeder:
        draft.add_pending(_pending("feeder", "unknown_element", "流程图画了加料或振动，触发方式要确认", "请确认加料/振动控制器的型号和触发方式", element={"type": "feeder"}), answers)

    excluded = _excluded(cylinders, valves, servos, motors, pressure_pos, pressure_neg, brackets, feeder, draft)

    role_rank = {role: index for index, role in enumerate(rules.get("role_order") or [])}
    ordered = sorted(
        draft.lines.values(),
        key=lambda line: (role_rank.get(line["role"], 500), line["code"]),
    )
    # 必选配套若角色不在排序表里，跟在主件后面：再按角色排一次即可
    return {
        "io": io,
        "plc_brand": brand or None,
        "loads_w": round(load_w, 1),
        "current_a": round(current, 2),
        "lines": ordered,
        "excluded": excluded,
        "pending_decisions": draft.pending,
        "library_warnings": library.warnings,
    }


def _excluded(cylinders, valves, servos, motors, pressure_pos, pressure_neg, brackets, feeder, draft: Draft) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def row(kind: str, name: str, reason: str) -> None:
        rows.append({
            "category": "不进清单",
            "kind": kind,
            "code": "—",
            "name": name,
            "model": "—",
            "qty": None,
            "status": "不进",
            "reason": reason,
            "estimate_mark": "",
        })

    bits = []
    if cylinders:
        shorts = []
        for item in sorted(cylinders, key=lambda row: row["node_id"] or 0):
            match = CYLINDER_SHORT.search(item["model"] or "")
            shorts.append(match.group(0) if match else (item["model"] or "未写型号"))
        bits.append("气缸 " + "、".join(shorts))
    if valves:
        labels = []
        if "真空阀" in valves:
            labels.append("真空阀")
        if "通大气阀" in valves:
            labels.append("通大气阀")
        bits.append("电磁阀（" + "、".join(labels) + "）")
    if servos:
        bits.append("伺服驱动器和电机")
    elif motors:
        bits.append("电机")
    if bits:
        row("field_mechanical", "，".join(bits), "由机械供，不进电气要料清单")
    if pressure_pos and pressure_neg:
        row("pressure", "主气压开关、吸盘负压开关", "都由机械供，不进电气要料清单。输入点照算。")
    elif pressure_pos:
        row("pressure", "主气压开关", "由机械供，不进电气要料清单。输入点照算。")
    elif pressure_neg:
        row("pressure", "吸盘负压开关", "由机械供，不进电气要料清单。输入点照算。")
    if servos and not any(item["brake"] for item in servos):
        row("brake", "伺服刹车继电器（2CO）", "伺服都不带刹车。")
    if not feeder:
        row("feeder", "加料 / 振动控制器", "本机不要。")
    if cylinders and brackets == 0:
        row("bracket", "磁性开关安装码", "气缸按规则直装，不需要安装码。")
    row("cable", "线槽和电缆", "按规则不进清单。继电器模组线是例外，已列在上面。")
    return rows


def draft_from_paths(
    flow: Any,
    lib_path: str | Path,
    rules_path: Optional[str | Path] = None,
    resolutions: Optional[list[dict[str, Any]]] = None,
    column_map: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    library = load_library(lib_path, column_map)
    return draft_parts(flow, library, load_rules(rules_path), resolutions)
