"""加载器件库。目录里的分类表、CSV、JSON 都收；非 7 列 Markdown 跳过。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from core.parts_adapters import (
    Part,
    parse_csv_file,
    parse_json_file,
    parse_markdown_file,
)


class Library:
    def __init__(self, parts: list[Part], warnings: Optional[list[str]] = None):
        self.parts = parts
        self.warnings = warnings or []
        self.by_code = {part.code: part for part in parts}

    def get(self, code: str) -> Optional[Part]:
        return self.by_code.get(code)

    def __len__(self) -> int:
        return len(self.parts)


def _load_file(path: Path, column_map: Optional[dict[str, str]]) -> list[Part]:
    suffix = path.suffix.lower()
    if suffix == ".md":
        return parse_markdown_file(path)
    if suffix == ".csv":
        return parse_csv_file(path, column_map)
    if suffix == ".json":
        return parse_json_file(path, column_map)
    return []


def load_library(path: str | Path, column_map: Optional[dict[str, str]] = None) -> Library:
    root = Path(path)
    if not root.exists():
        raise FileNotFoundError(f"器件库不存在：{root}")
    files = [root] if root.is_file() else sorted(p for p in root.iterdir() if p.is_file())
    parts: list[Part] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for file in files:
        try:
            loaded = _load_file(file, column_map)
        except (OSError, ValueError) as exc:
            warnings.append(f"{file.name}: {exc}")
            continue
        for part in loaded:
            if part.code in seen:
                warnings.append(f"重复编码 {part.code}，保留先读到的一条")
                continue
            seen.add(part.code)
            parts.append(part)
    return Library(parts, warnings)


def library_from_parts(parts: list[Any]) -> Library:
    clean = [part for part in parts if isinstance(part, Part)]
    return Library(clean)
