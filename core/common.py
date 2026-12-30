"""各功能共用的小工具。"""

from __future__ import annotations

from typing import Any


def command_rest(event: Any) -> str:
    """去掉指令名后的参数文本，例如 `回退 2` -> `2`。"""
    parts = (getattr(event, "message_str", "") or "").strip().split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


def command_prefix(context: Any, umo: str) -> str:
    """当前会话的指令前缀，取配置里的第一个；没设前缀时为空，用于在提示里写出能直接发送的指令。"""
    prefixes = context.get_config(umo=umo).get("wake_prefix") or []
    return next((item for item in prefixes if item), "")
