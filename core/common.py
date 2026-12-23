"""各功能共用的小工具。"""

from __future__ import annotations

from typing import Any


def command_rest(event: Any) -> str:
    """去掉指令名后的参数文本，例如 `回退 2` -> `2`。"""
    parts = (getattr(event, "message_str", "") or "").strip().split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""
