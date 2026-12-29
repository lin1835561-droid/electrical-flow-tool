"""把要料清单写成 UTF-8 BOM 的 CSV，方便 Windows Excel 直接打开。"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any, Union

CSV_COLUMNS = ("分类", "物料编码", "物料名称", "型号", "数量", "选型依据", "状态", "初估标记")


def draft_rows(draft: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in draft.get("lines") or []:
        if isinstance(line, dict):
            rows.append(line)
    for line in draft.get("excluded") or []:
        if isinstance(line, dict):
            rows.append(line)
    return rows


def draft_to_csv(draft: dict[str, Any]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for line in draft_rows(draft):
        qty = line.get("qty")
        qty_text = "—" if qty in (None, "—") else str(qty)
        writer.writerow([
            line.get("category") or "",
            line.get("code") or "",
            line.get("name") or "",
            line.get("model") or "",
            qty_text,
            line.get("reason") or "",
            line.get("status") or "",
            line.get("estimate_mark") or "",
        ])
    return "\ufeff" + buffer.getvalue()


def write_csv(path: Union[str, Path], text: str) -> None:
    Path(path).write_bytes(text.encode("utf-8"))
