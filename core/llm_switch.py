"""当前会话的大模型聊天开关。"""

from __future__ import annotations

import asyncio
from typing import Any

from astrbot.core.session_overrides import get_overrides, update_overrides

from .common import command_prefix
from .i18n import translate
from .persona import INHERIT_WORDS
from .runner import profile_config

ENABLE_PATH = "provider_settings.enable"


async def is_enabled(context: Any, umo: str) -> bool:
    """本会话没有单独设置时，取配置文件里的值。"""
    enabled = (await get_overrides(umo)).get(ENABLE_PATH)
    if enabled is None:
        enabled = (profile_config(context, umo).get("provider_settings") or {}).get("enable", True)
    return bool(enabled)


class LLMSwitch:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()  # 连续发送时逐条处理，避免两次切换互相抵消

    async def toggle(self, context: Any, umo: str, mode: str = "") -> str:
        """没有参数时切换开关，「默认」去掉本会话的单独设置。"""
        locale = await context.get_locale(umo)
        mode = mode.strip()
        if mode in INHERIT_WORDS:
            await update_overrides(umo, {ENABLE_PATH: None})
            return translate("llm.inherit_done", locale)
        if mode:
            return translate("llm.usage", locale, p=command_prefix(context, umo))
        async with self._lock:
            enabled = await is_enabled(context, umo)
            await update_overrides(umo, {ENABLE_PATH: not enabled})
        return translate("llm.off" if enabled else "llm.on", locale)
