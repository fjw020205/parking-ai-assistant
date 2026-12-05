"""以 HTTP 方式启动停车助手 MCP 服务（默认 127.0.0.1:8765/mcp）。

用法：python scripts/run_mcp.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from parking_assistant import mcp

if __name__ == "__main__":
    mcp.run(transport="http", host="127.0.0.1", port=8765, path="/mcp")
