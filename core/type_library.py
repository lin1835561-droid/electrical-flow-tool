"""自定义执行器 / 检测类型。全项目共用一份文件，不放进某个工程。

data/type_library.json:
    { "executors": [ {...} ], "detections": [ {...} ] }

一条类型：id、name、fields。执行器还可以有 di / do（没写 do 时计数按 1，没写 di 时按 0）。
字段：key、label、kind=text|number|select，select 带 options。
"""

from __future__ import annotations

import json
import os
from typing import Any

import config

_KINDS = ("executors", "detections")
_FIELD_KINDS = ("text", "number", "select")


def library_path() -> str:
    return config.TYPE_LIBRARY_JSON


def empty_library() -> dict[str, list]:
    return {"executors": [], "detections": []}


def _read() -> dict[str, list]:
    path = library_path()
    if not os.path.exists(path):
        return empty_library()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return empty_library()
    if not isinstance(raw, dict):
        return empty_library()
    out = empty_library()
    for kind in _KINDS:
        items = raw.get(kind)
        if isinstance(items, list):
            out[kind] = [item for item in items if isinstance(item, dict)]
    return out


def _write(data: dict[str, list]) -> None:
    path = library_path()
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def _as_str(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _as_count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and (value != value or not value.is_integer()):
        return None
    number = int(value)
    if number < 0:
        return None
    return number


def _clean_field(raw: Any, index: int) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    label = _as_str(raw.get("label"))
    if not label:
        return None
    kind = _as_str(raw.get("kind")) or "text"
    if kind not in _FIELD_KINDS:
        return None
    key = _as_str(raw.get("key")) or ("f" + str(index))
    field: dict[str, Any] = {"key": key, "label": label, "kind": kind}
    if kind == "select":
        options = raw.get("options")
        if isinstance(options, str):
            options = [part.strip() for part in options.split(",") if part.strip()]
        if not isinstance(options, list):
            return None
        cleaned = []
        for item in options:
            text = _as_str(item)
            if text and text not in cleaned:
                cleaned.append(text)
        if not cleaned:
            return None
        field["options"] = cleaned
    return field


def _clean_entry(raw: Any, kind: str, existing_id: str | None = None) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    name = _as_str(raw.get("name"))
    if not name:
        return None
    fields_raw = raw.get("fields")
    fields = []
    if isinstance(fields_raw, list):
        for i, item in enumerate(fields_raw, start=1):
            field = _clean_field(item, i)
            if field is None and isinstance(item, dict) and _as_str(item.get("label")):
                return None
            if field is not None:
                fields.append(field)
    entry: dict[str, Any] = {
        "id": existing_id or _as_str(raw.get("id")),
        "name": name,
        "fields": fields,
    }
    if kind == "executors":
        di = _as_count(raw.get("di"))
        do = _as_count(raw.get("do"))
        entry["di"] = 0 if di is None else di
        entry["do"] = 1 if do is None else do
    return entry


def _next_id(items: list[dict[str, Any]], prefix: str) -> str:
    highest = 0
    for item in items:
        text = item.get("id")
        if not isinstance(text, str) or not text.startswith(prefix):
            continue
        tail = text[len(prefix):]
        if tail.isdigit():
            highest = max(highest, int(tail))
    return prefix + str(highest + 1)


def load_library() -> dict[str, list]:
    return _read()


def create_type(kind: str, raw: Any) -> dict[str, Any] | None:
    if kind not in _KINDS:
        return None
    data = _read()
    entry = _clean_entry(raw, kind)
    if entry is None:
        return None
    prefix = "ex-" if kind == "executors" else "det-"
    entry["id"] = _next_id(data[kind], prefix)
    data[kind].append(entry)
    _write(data)
    return entry


def update_type(kind: str, type_id: str, raw: Any) -> dict[str, Any] | None:
    if kind not in _KINDS:
        return None
    data = _read()
    for index, item in enumerate(data[kind]):
        if item.get("id") != type_id:
            continue
        entry = _clean_entry(raw, kind, existing_id=type_id)
        if entry is None:
            return None
        data[kind][index] = entry
        _write(data)
        return entry
    return None


def delete_type(kind: str, type_id: str) -> bool:
    if kind not in _KINDS:
        return False
    data = _read()
    kept = [item for item in data[kind] if item.get("id") != type_id]
    if len(kept) == len(data[kind]):
        return False
    data[kind] = kept
    _write(data)
    return True
