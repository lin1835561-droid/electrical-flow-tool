"""要料清单硬校验：编码在库、数量为正整数、必配成对、机械供货项不进电气清单。"""

from __future__ import annotations

from typing import Any, Optional

from core.parts_library import Library


def _qty_map(lines: list[dict[str, Any]]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for line in lines:
        code = line.get("code")
        qty = line.get("qty")
        if not isinstance(code, str) or not code or code == "—":
            continue
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            continue
        totals[code] = totals.get(code, 0) + qty
    return totals


def _electrical_lines(payload: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if isinstance(payload, dict) and isinstance(payload.get("lines"), list):
        lines = [item for item in payload["lines"] if isinstance(item, dict)]
        pending = payload.get("pending_decisions") if isinstance(payload.get("pending_decisions"), list) else []
        return lines, [item for item in pending if isinstance(item, dict)]
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)], []
    return [], []


def _is_mechanical(part: Any, line: dict[str, Any], rules: dict[str, Any]) -> bool:
    if line.get("supply") == "mechanical":
        return True
    name = " ".join(
        str(value)
        for value in (line.get("name"), getattr(part, "name", ""), getattr(part, "model", ""))
        if value
    )
    for word in rules.get("mechanical_name_contains") or []:
        if word and word in name:
            return True
    spec_type = ""
    if part is not None:
        spec_type = part.spec("类型")
    for word in rules.get("mechanical_spec_type_contains") or []:
        if word and word in spec_type:
            return True
    return False


def _deferred(part: Any, rules: dict[str, Any]) -> bool:
    model = getattr(part, "model", "") or ""
    for word in rules.get("accessory_defer_model_contains") or []:
        if word and word in model:
            return True
    return False


def check_parts(
    payload: Any,
    library: Library,
    rules: dict[str, Any],
    pending: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    lines, payload_pending = _electrical_lines(payload)
    if pending is None:
        pending = payload_pending
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    active = [line for line in lines if line.get("status") != "不进"]

    for line in active:
        code = line.get("code")
        qty = line.get("qty")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            errors.append({
                "kind": "bad_qty",
                "code": code,
                "qty": qty,
                "message": "数量必须是正整数",
            })
        if not isinstance(code, str) or not code or library.get(code) is None:
            errors.append({
                "kind": "unknown_code",
                "code": code,
                "message": "物料编码不在当前器件库中",
            })
            continue
        part = library.get(code)
        if _is_mechanical(part, line, rules):
            errors.append({
                "kind": "mechanical_in_electrical",
                "code": code,
                "message": "机械供货项不能写入电气要料清单",
            })

    totals = _qty_map(active)
    tags = set(rules.get("accessory_enforce_tags") or ["必选", "配套"])
    for code, qty in totals.items():
        part = library.get(code)
        if part is None or _deferred(part, rules):
            continue
        for group in part.accessories:
            if group.tag not in tags:
                continue
            known = [item for item in group.codes if library.get(item) is not None]
            if not known:
                errors.append({
                    "kind": "missing_accessory",
                    "code": code,
                    "accessory": group.codes,
                    "message": "库中配套编码不在当前器件库",
                })
                continue
            if group.alternative:
                hits = [item for item in known if totals.get(item, 0) == qty]
                if len(hits) != 1:
                    errors.append({
                        "kind": "missing_accessory",
                        "code": code,
                        "accessory": known,
                        "message": "配套件数量不匹配，应在候选里选一件且数量一致",
                    })
            else:
                for item in known:
                    if totals.get(item, 0) != qty:
                        errors.append({
                            "kind": "missing_accessory",
                            "code": code,
                            "accessory": item,
                            "message": "必配或配套件缺失，或数量与主件不一致",
                        })

    if pending:
        warnings.append({
            "kind": "unresolved_pending",
            "count": len(pending),
            "ids": [item.get("id") for item in pending],
            "message": "仍有待判断项，清单还不能终审",
        })

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "pending_decisions": pending or [],
    }
