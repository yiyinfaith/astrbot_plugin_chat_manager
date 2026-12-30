"""各功能共用的小工具。"""

from __future__ import annotations

from typing import Any

from astrbot.core.star.filter.command import CommandFilter
from astrbot.core.star.star_handler import star_handlers_registry

BUILTIN_COMMANDS = "astrbot.builtin_stars.builtin_commands.main_"


def command_rest(event: Any) -> str:
    """去掉指令名后的参数文本，例如 `回退 2` -> `2`。"""
    parts = (getattr(event, "message_str", "") or "").strip().split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


def command_prefix(context: Any, umo: str) -> str:
    """当前会话的指令前缀，取配置里的第一个；没设前缀时为空，用于在提示里写出能直接发送的指令。"""
    prefixes = context.get_config(umo=umo).get("wake_prefix") or []
    return next((item for item in prefixes if item), "")


def _builtin_names(handler_name: str) -> list[str]:
    """AstrBot 自带指令现在能用的名字：当前指令名，原名还是别名时也算上；指令被停用时为空。"""
    handler = star_handlers_registry.get_handler_by_full_name(BUILTIN_COMMANDS + handler_name)
    if handler is None or not handler.enabled:
        return []
    command = next((item for item in handler.event_filters if isinstance(item, CommandFilter)), None)
    if command is None:
        return []
    original = getattr(command, "_original_command_name", command.command_name)
    names = [command.command_name]
    if original in command.alias and original not in names:
        names.append(original)
    return names


def reset_commands() -> list[str]:
    """清空当前对话的指令名，用户可能在面板里改过。"""
    return _builtin_names("reset")


def new_command() -> str:
    """新建对话的指令名，查不到时用原名。"""
    return next(iter(_builtin_names("new_conv")), "new")
