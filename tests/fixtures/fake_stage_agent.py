#!/usr/bin/env python3
"""测试用本机 Agent：核对任务内容后按当前环节提交。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core.agent_session import attach_session, submit_output

REQUIRED = ("当前环节", "本环节规则", "当前流程图", "器件库位置", "上一环节交接")


def main() -> int:
    prompt = sys.argv[-1] if len(sys.argv) > 1 else ""
    missing = [item for item in REQUIRED if item not in prompt]
    if missing:
        sys.stderr.write("任务缺少：" + "、".join(missing) + "\n")
        return 2
    attached = attach_session({})
    stage = int(attached.get("stage") or 0)
    if stage == 1:
        submit_output({
            "findings": [{"node_id": 14, "issue": "通大气未勾 break_only"}],
            "complete": True,
        })
    elif stage == 3:
        submit_output({
            "resolutions": [
                {"kind": "break_only", "node_id": 14, "value": True},
                {"kind": "plc_brand", "value": "欧姆龙"},
            ],
            "complete": True,
        })
    elif stage == 5:
        submit_output({
            "summary": "清单与点数可交付",
            "system_suggestions": ["流程图应默认提示单独破真空勾选"],
            "complete": True,
        })
    else:
        sys.stderr.write(f"当前环节 {stage} 不由 Agent 提交\n")
        return 3
    sys.stdout.write(f"submitted stage {stage}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
