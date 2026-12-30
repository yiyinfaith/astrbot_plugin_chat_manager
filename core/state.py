"""对话状态：当前对话的基本情况、人格、模型，以及上下文长度和累计用量。"""

from __future__ import annotations

import inspect
from datetime import datetime
from typing import Any

from .compact import actual_input, context_limit, pick_provider
from .conversation import is_isolated
from .i18n import translate
from .llm_switch import is_enabled
from .persona import described_persona
from .rewind import count_rounds, load_history
from .runner import agent_runtime


async def _total_usage(context: Any, cid: str) -> tuple[int, int, int]:
    """这个对话所有模型请求累计的输入、其中命中缓存的输入、输出 Token，口径和 AstrBot 的 /stats 一致。"""
    from sqlalchemy import func, select

    from astrbot.core.db.chat_usage import chat_usage

    columns = chat_usage.c
    async with context.get_db().get_db() as session:
        row = (await session.execute(
            select(*(func.coalesce(func.sum(column), 0) for column in (
                columns.token_input_other, columns.token_input_cached, columns.token_output,
            ))).where(columns.conversation_id == cid)
        )).one()
    return row[0] + row[1], row[1], row[2]


def _compression_line(agent_config: dict, limit: int, tokens: int | None, locale: str) -> str:
    """AstrBot 会在上下文达到上限的一定比例时自动压缩或丢弃旧对话，比例取自它的压缩器。"""
    from astrbot.core.agent.context.compressor import LLMSummaryCompressor
    from astrbot.core.config.agent_runner import resolve_context_compression_config

    ratio = inspect.signature(LLMSummaryCompressor).parameters["compression_threshold"].default
    threshold = int(limit * ratio)
    settings = resolve_context_compression_config(agent_config.get("compression") or {})
    # 较新的 AstrBot 去掉了「丢弃旧对话」的选项，只会自动压缩，也就没有这一项设置
    strategy = settings.get("context_limit_reached_strategy", "llm_compress")
    text = translate(
        "state.compress" if strategy == "llm_compress" else "state.truncate", locale, threshold=threshold)
    if not tokens:
        return text
    if tokens > threshold:
        return text + translate("state.compress_due", locale)
    return text + translate("state.compress_left", locale, left=threshold - tokens)


async def _context_lines(context: Any, umo: str, conversation: Any, rounds: int | str, provider: Any, locale: str) -> list[str]:
    """上下文长度、自动压缩和累计用量。长度取模型接口最近一次实际收到的全部输入，不是历次请求的累计。"""
    agent_config = (context.get_config(umo=umo).get("agent") or {}).get("config") or {}
    last, tokens = await actual_input(context, conversation.cid, conversation.token_usage or 0)
    if not rounds:
        tokens = None  # 用 /reset 清空后，之前的用量不再代表当前上下文
    if provider is None and last is not None:
        provider = context.get_provider_by_id(last.provider_id)
    model = provider.get_model() if provider else ""
    # 有的模型元数据里上限是 0，表示不知道，这时 AstrBot 也不会自动压缩
    limit = context_limit(provider, model, agent_config)
    if not tokens:
        lines = [translate("state.context_empty", locale)]
    elif limit > 0:
        lines = [translate("state.context", locale, tokens=tokens, limit=limit, ratio=tokens / limit)]
    else:
        lines = [translate("state.context_no_limit", locale, tokens=tokens)]
    if limit > 0:
        lines.append(_compression_line(agent_config, limit, tokens, locale))

    total, cached, output = await _total_usage(context, conversation.cid)
    if total:
        lines.append(translate("state.usage", locale, input=total, output=output, cached=cached / total))
    return lines


async def describe(context: Any, conv_mgr: Any, event: Any) -> str:
    umo = event.unified_msg_origin
    locale = await context.get_locale(umo)
    is_astrbot = agent_runtime(context.get_config(umo=umo)) == "astrbot"

    lines = [translate("state.header", locale)]
    conversation, rounds = None, 0
    if is_astrbot:
        cid = await conv_mgr.get_curr_conversation_id(umo)
        conversation = await conv_mgr.get_conversation(umo, cid) if cid else None
        if conversation:
            try:
                rounds = count_rounds(load_history(conversation.history))
            except (ValueError, TypeError):
                rounds = "?"  # 历史记录损坏，其余信息照常显示
            title = conversation.title or translate("conv.new_title", locale)
            lines += [
                translate("state.title", locale, title=title, cid=cid[:4]),
                translate(
                    "state.created", locale, rounds=rounds,
                    created=datetime.fromtimestamp(conversation.created_at).strftime("%Y-%m-%d %H:%M")),
            ]
        else:
            lines.append(translate("state.no_conversation", locale))

    lines.append(translate("state.persona", locale, name=await described_persona(context, event, locale)))
    provider = await pick_provider(context, umo, "") if is_astrbot else None
    switch = translate("state.llm_on" if await is_enabled(context, umo) else "state.llm_off", locale)
    lines.append(translate("state.llm", locale, state=f"{switch} · {provider.get_model()}" if provider else switch))
    if not event.get_group_id():
        isolation = "state.isolation_private"
    else:
        isolation = "state.isolation_personal" if is_isolated(context, event) else "state.isolation_group"
    lines.append(translate(isolation, locale))

    if not is_astrbot:
        lines += ["", translate("state.third_party", locale)]
    elif conversation:
        lines += ["", *await _context_lines(context, umo, conversation, rounds, provider, locale)]
    return "\n".join(lines)
