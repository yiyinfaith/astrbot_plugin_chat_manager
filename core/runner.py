"""Agent 运行时相关：识别当前运行时，清理第三方运行时自己保存的对话。"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from astrbot.api import logger, sp
from astrbot.core.agent.runners.deerflow.constants import DEERFLOW_PROVIDER_TYPE, DEERFLOW_THREAD_ID_KEY
from astrbot.core.agent.runners.deerflow.deerflow_api_client import DeerFlowAPIClient
from astrbot.core.utils.error_redaction import safe_error

# 第三方运行时 -> 保存对话 ID 的键
THIRD_PARTY_SESSION_KEYS = {
    "dify": "dify_conversation_id",
    "coze": "coze_conversation_id",
    "dashscope": "dashscope_conversation_id",
    DEERFLOW_PROVIDER_TYPE: DEERFLOW_THREAD_ID_KEY,
}
THIRD_PARTY_NAMES = ", ".join(THIRD_PARTY_SESSION_KEYS)
# 还没删掉的 DeerFlow 线程，留着下次重试
DEERFLOW_PENDING_KEY = f"{DEERFLOW_THREAD_ID_KEY}_cleanup"
_cleanup_locks: dict[str, asyncio.Lock] = {}


def agent_runtime(config: Mapping[str, Any]) -> str:
    return str((config.get("agent") or {}).get("runtime") or "astrbot")


def profile_config(context: Any, umo: str) -> Any:
    """会话所用的配置文件本身，不含会话的单独设置。"""
    configs = context.astrbot_config_mgr
    return configs.confs.get(configs.get_conf_info(umo)["id"]) or configs.confs["default"]


async def clear_runner_state(context: Any, umo: str, runtime: str) -> bool:
    """清掉第三方运行时的对话，返回是否已清理完。"""
    key = THIRD_PARTY_SESSION_KEYS.get(runtime)
    if not key:
        return True
    if runtime != DEERFLOW_PROVIDER_TYPE:
        await sp.remove_async(scope="umo", scope_id=umo, key=key)
        return True
    async with _cleanup_locks.setdefault(umo, asyncio.Lock()):
        try:
            return await _delete_deerflow_threads(context, umo)
        except Exception as exc:
            logger.warning(f"[对话管理] 清理 DeerFlow 线程失败（{umo}）: {safe_error('', exc)}")
            return False


async def _save_pending(umo: str, thread_ids: list[str]) -> None:
    if thread_ids:
        await sp.put_async(scope="umo", scope_id=umo, key=DEERFLOW_PENDING_KEY, value=thread_ids)
    else:
        await sp.remove_async(scope="umo", scope_id=umo, key=DEERFLOW_PENDING_KEY)


async def _delete_deerflow_threads(context: Any, umo: str) -> bool:
    """先把线程 ID 记到待清理列表再逐个删除，删除失败的留在列表里，下次可以重试。"""
    current = await sp.get_async(scope="umo", scope_id=umo, key=DEERFLOW_THREAD_ID_KEY, default="")
    saved = await sp.get_async(scope="umo", scope_id=umo, key=DEERFLOW_PENDING_KEY, default=[])
    pending = [item for item in saved if isinstance(item, str) and item] if isinstance(saved, list) else []
    if current and current not in pending:
        pending.append(current)
        await _save_pending(umo, pending)
    if not pending:
        return True

    config = (context.get_config(umo=umo).get("agent") or {}).get("config") or {}
    client = DeerFlowAPIClient(
        api_base=config.get("deerflow_api_base", "http://127.0.0.1:2026"),
        api_key=config.get("deerflow_api_key", ""),
        auth_header=config.get("deerflow_auth_header", ""),
        proxy=config.get("proxy", ""),
    )
    try:
        for thread_id in list(pending):
            try:
                await client.delete_thread(thread_id)
            except Exception as exc:
                logger.warning(f"[对话管理] 删除 DeerFlow 线程失败（{umo}）: {safe_error('', exc)}")
                continue
            # 删除期间可能已经开始了新线程，只清掉自己删的这个
            latest = await sp.get_async(scope="umo", scope_id=umo, key=DEERFLOW_THREAD_ID_KEY, default="")
            if latest == thread_id:
                await sp.remove_async(scope="umo", scope_id=umo, key=DEERFLOW_THREAD_ID_KEY)
            pending.remove(thread_id)
            await _save_pending(umo, pending)
    finally:
        try:
            await client.close()
        except Exception as exc:
            logger.warning(f"[对话管理] 关闭 DeerFlow 连接失败: {safe_error('', exc)}")
    return not pending
