"""按上下游分层、并行分支左右展开，给节点写 canvas 坐标。"""

from __future__ import annotations

from typing import Any, Optional

NODE_W = 160
NODE_H = 50
ORIGIN_X = 80
ORIGIN_Y = 60
GAP_X = 220
GAP_Y = 120


def _as_int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(round(value))
    return None


def _canvas_xy(node: dict[str, Any]) -> tuple[Optional[int], Optional[int]]:
    canvas = node.get("canvas") if isinstance(node.get("canvas"), dict) else {}
    return _as_int(canvas.get("x")), _as_int(canvas.get("y"))


def out_edges(node: dict[str, Any]) -> list[tuple[str, int]]:
    seen: set[tuple[str, int]] = set()
    edges: list[tuple[str, int]] = []

    def push(action: str, target: Any) -> None:
        tid = _as_int(target)
        if tid is None:
            return
        key = (action, tid)
        if key in seen:
            return
        seen.add(key)
        edges.append(key)

    flow = node.get("flow") if isinstance(node.get("flow"), dict) else {}
    outcomes = node.get("outcomes") if isinstance(node.get("outcomes"), list) else []
    if node.get("type") == "branch":
        for item in outcomes:
            if isinstance(item, dict):
                push("parallel", item.get("target_node"))
        push("parallel", flow.get("on_success_next_step"))
        push("parallel", flow.get("on_fail_next_step"))
        return edges
    for item in outcomes:
        if isinstance(item, dict):
            push(str(item.get("action_type") or "on_success"), item.get("target_node"))
    push("on_success", flow.get("on_success_next_step"))
    push("on_fail", flow.get("on_fail_next_step"))
    return edges


def _boxes_overlap(ax: int, ay: int, bx: int, by: int) -> bool:
    return not (ax + NODE_W <= bx or bx + NODE_W <= ax or ay + NODE_H <= by or by + NODE_H <= ay)


def layout_nodes(nodes: list[dict[str, Any]], keep_existing: bool = False) -> list[dict[str, Any]]:
    by_id = {int(n["node_id"]): n for n in nodes if isinstance(n.get("node_id"), int)}
    ids = list(by_id)
    adj: dict[int, list[int]] = {i: [] for i in ids}
    indeg: dict[int, int] = {i: 0 for i in ids}
    for node in nodes:
        src = node.get("node_id")
        if src not in by_id:
            continue
        for _action, tgt in out_edges(node):
            if tgt not in by_id or tgt == src:
                continue
            if tgt not in adj[src]:
                adj[src].append(tgt)
                indeg[tgt] += 1

    starts = [i for i in ids if indeg[i] == 0] or (ids[:1] if ids else [])
    rank = {i: 0 for i in starts}
    queue = list(starts)
    seen_walk = set(starts)
    while queue:
        cur = queue.pop(0)
        for tgt in adj[cur]:
            nxt = rank[cur] + 1
            if tgt not in rank or nxt > rank[tgt]:
                rank[tgt] = nxt
            if tgt not in seen_walk:
                seen_walk.add(tgt)
                queue.append(tgt)
    leftover = [i for i in ids if i not in rank]
    base = (max(rank.values()) + 1) if rank else 0
    for offset, nid in enumerate(leftover):
        rank[nid] = base + offset

    layers: dict[int, list[int]] = {}
    for nid in ids:
        layers.setdefault(rank[nid], []).append(nid)

    parent_order: dict[int, float] = {}
    placed: dict[int, tuple[int, int]] = {}
    occupied: list[tuple[int, int]] = []

    if keep_existing:
        for nid, node in by_id.items():
            x, y = _canvas_xy(node)
            if x is None or y is None:
                continue
            placed[nid] = (x, y)
            occupied.append((x, y))

    max_cols = max((len(v) for v in layers.values()), default=1)
    mid = ORIGIN_X + ((max_cols - 1) * GAP_X) / 2

    for layer_idx in sorted(layers):
        members = layers[layer_idx]
        members.sort(key=lambda nid: (parent_order.get(nid, nid), nid))
        width = (len(members) - 1) * GAP_X
        start_x = int(round(mid - width / 2))
        y = ORIGIN_Y + layer_idx * GAP_Y
        for col, nid in enumerate(members):
            if nid in placed:
                parent_order[nid] = placed[nid][0]
                for child in adj[nid]:
                    parent_order[child] = parent_order.get(child, 0) + placed[nid][0]
                continue
            x = start_x + col * GAP_X
            while any(_boxes_overlap(x, y, ox, oy) for ox, oy in occupied):
                x += GAP_X
            placed[nid] = (x, y)
            occupied.append((x, y))
            for child in adj[nid]:
                parent_order[child] = parent_order.get(child, 0) + x

    for nid, node in by_id.items():
        x, y = placed.get(nid, (ORIGIN_X, ORIGIN_Y))
        node["canvas"] = {"x": x, "y": y}
    return nodes


def nodes_overlap(nodes: list[dict[str, Any]]) -> bool:
    boxes: list[tuple[int, int]] = []
    for node in nodes:
        x, y = _canvas_xy(node)
        if x is None or y is None:
            return True
        for ox, oy in boxes:
            if _boxes_overlap(x, y, ox, oy):
                return True
        boxes.append((x, y))
    return False
