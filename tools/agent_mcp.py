#!/usr/bin/env python3
"""电气流程工具的本机 MCP stdio 入口。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.agent_mcp import force_utf8_stdio, serve_stdio


if __name__ == "__main__":
    force_utf8_stdio()
    serve_stdio()
