"""器件库适配器：佳龙 7 列 Markdown、通用 CSV、通用 JSON。

内部统一成 Part。列名映射由调用方传入，代码里不写物料编码。
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

CATALOG_HEADERS = ("物料编码", "物料名称", "型号", "配套/对应", "选型要点", "适配", "备注")
CODE_RE = re.compile(r"\b\d[A-Z]{2}\d{8,12}\b")
ACCESSORY_TAGS = ("必选", "配套", "选配", "按缸型选配")
BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)

DEFAULT_COLUMNS = {
    "code": ("code", "物料编码", "编码"),
    "name": ("name", "物料名称", "名称"),
    "model": ("model", "型号"),
    "category": ("category", "分类"),
    "notes": ("notes", "备注"),
    "specs": ("specs", "选型要点", "规格"),
    "fit": ("fit", "适配"),
    "accessories": ("accessories", "配套/对应", "配套"),
}


@dataclass
class Accessory:
    codes: list[str]
    tag: str
    alternative: bool = False


@dataclass
class Part:
    code: str
    name: str
    model: str
    category: str = ""
    notes: str = ""
    specs: dict[str, str] = field(default_factory=dict)
    fit: str = ""
    accessories: list[Accessory] = field(default_factory=list)
    source_file: str = ""

    def spec(self, key: str) -> str:
        return self.specs.get(key, "")


def _plain(text: Any) -> str:
    if text is None:
        return ""
    raw = BR_RE.sub("\n", str(text))
    return " ".join(raw.split())


def _lines(text: Any) -> list[str]:
    if text is None:
        return []
    raw = BR_RE.sub("\n", str(text))
    return [line.strip() for line in raw.splitlines() if line.strip()]


def parse_specs(text: Any) -> dict[str, str]:
    if isinstance(text, dict):
        return {str(k): str(v) for k, v in text.items()}
    specs: dict[str, str] = {}
    for line in _lines(text):
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key:
            specs[key] = value.strip()
    return specs


def parse_accessories(text: Any) -> list[Accessory]:
    """解析「配套/对应」。同一格里的【必选】/【配套】会补到没写标签的分段。"""
    if isinstance(text, list):
        out: list[Accessory] = []
        for item in text:
            if isinstance(item, str):
                out.extend(parse_accessories(item))
                continue
            if not isinstance(item, dict):
                continue
            codes = item.get("codes") or item.get("code")
            if isinstance(codes, str):
                codes = CODE_RE.findall(codes) or [codes]
            if not isinstance(codes, list):
                continue
            clean = [str(code).strip() for code in codes if str(code).strip()]
            if not clean:
                continue
            tag = str(item.get("tag") or item.get("required") or "").strip()
            if tag in ("true", "True", "1"):
                tag = "必选"
            out.append(Accessory(clean, tag, bool(item.get("alternative")) or len(clean) > 1 and bool(item.get("alternative"))))
        return out
    raw = "" if text is None else str(text)
    if not raw.strip():
        return []
    cell_tags = [tag for tag in ACCESSORY_TAGS if f"【{tag}】" in raw]
    inherited = cell_tags[0] if len(cell_tags) == 1 else ""
    groups: list[Accessory] = []
    for segment in re.split(r"<br\s*/?>|\n|、", raw, flags=re.IGNORECASE):
        codes = CODE_RE.findall(segment)
        if not codes:
            continue
        tag = ""
        for name in ACCESSORY_TAGS:
            if f"【{name}】" in segment:
                tag = name
                break
        if not tag:
            tag = inherited
        groups.append(Accessory(codes, tag, "/" in segment and len(codes) > 1))
    return groups


def _mapped_value(row: dict[str, Any], field_name: str, column_map: Optional[dict[str, str]]) -> Any:
    if column_map and field_name in column_map:
        return row.get(column_map[field_name])
    for alias in DEFAULT_COLUMNS.get(field_name, (field_name,)):
        if alias in row and row.get(alias) not in (None, ""):
            return row.get(alias)
    return row.get(field_name)


def part_from_row(row: dict[str, Any], source_file: str, column_map: Optional[dict[str, str]] = None, category: str = "") -> Optional[Part]:
    code = _plain(_mapped_value(row, "code", column_map))
    if not code:
        return None
    specs_raw = _mapped_value(row, "specs", column_map)
    return Part(
        code=code,
        name=_plain(_mapped_value(row, "name", column_map)),
        model=_plain(_mapped_value(row, "model", column_map)),
        category=_plain(_mapped_value(row, "category", column_map)) or category,
        notes=_plain(_mapped_value(row, "notes", column_map)),
        specs=parse_specs(specs_raw),
        fit=_plain(_mapped_value(row, "fit", column_map)),
        accessories=parse_accessories(_mapped_value(row, "accessories", column_map)),
        source_file=source_file,
    )


def _split_md_row(line: str) -> Optional[list[str]]:
    text = line.strip()
    if not text.startswith("|"):
        return None
    cells = [cell.strip() for cell in text.strip("|").split("|")]
    return cells


def _is_separator(cells: list[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells)


def parse_markdown(text: str, source_file: str = "") -> list[Part]:
    """只收 7 列表头的分类表。手册、对照表、体检报告没有这组表头，返回空。"""
    lines = text.splitlines()
    category = ""
    for line in lines:
        if line.startswith("# "):
            category = line[2:].strip()
            break
    parts: list[Part] = []
    index = 0
    while index < len(lines):
        cells = _split_md_row(lines[index])
        if cells is None or tuple(cells) != CATALOG_HEADERS:
            index += 1
            continue
        index += 1
        if index < len(lines):
            sep = _split_md_row(lines[index])
            if sep is not None and _is_separator(sep):
                index += 1
        while index < len(lines):
            row = _split_md_row(lines[index])
            if row is None:
                break
            index += 1
            if _is_separator(row) or len(row) < 7:
                continue
            mapped = dict(zip(CATALOG_HEADERS, row[:7]))
            part = part_from_row(mapped, source_file, category=category)
            if part is not None:
                parts.append(part)
        # 同一文件后面若还有表，继续找
    return parts


def parse_markdown_file(path: Path) -> list[Part]:
    return parse_markdown(path.read_text(encoding="utf-8-sig"), path.name)


def parse_csv_file(path: Path, column_map: Optional[dict[str, str]] = None) -> list[Part]:
    parts: list[Part] = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            part = part_from_row(row, path.name, column_map)
            if part is not None:
                parts.append(part)
    return parts


def parse_json_file(path: Path, column_map: Optional[dict[str, str]] = None) -> list[Part]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(payload, dict):
        rows = payload.get("parts") or payload.get("items") or payload.get("library") or []
    else:
        rows = payload
    if not isinstance(rows, list):
        return []
    parts: list[Part] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        part = part_from_row(row, path.name, column_map)
        if part is not None:
            parts.append(part)
    return parts
