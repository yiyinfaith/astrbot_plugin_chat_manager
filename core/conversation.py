"""对话的查看、切换、重命名和删除。每个函数返回要回复的文字。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from astrbot.core.utils.active_event_registry import active_event_registry

from .common import command_prefix, new_command
from .i18n import translate
from .persona import current_persona_name
from .rewind import load_history, plain_text
from .runner import THIRD_PARTY_NAMES, THIRD_PARTY_SESSION_KEYS, agent_runtime, clear_runner_state

PAGE_SIZE = 6
MAX_LINE = 150


def _clean_group_context(event: Any) -> None:
    """让 AstrBot 顺便清掉群聊的临时上下文。"""
    event.set_extra("_clean_group_context_session", True)


def is_isolated(context: Any, event: Any) -> bool:
    """是否每人一个会话。群聊以实际生效的隔离状态为准，有的平台不支持。"""
    isolated = event.get_extra("_session_isolated", None) if event.get_group_id() else None
    if isolated is None:
        settings = context.get_config(umo=event.unified_msg_origin).get("platform_settings") or {}
        isolated = settings.get("unique_session", False)
    return bool(isolated)


def _history_lines(messages: list[dict]) -> list[str]:
    """用户能看到的文字，最近一轮在前，同一轮里先问后答；不含系统注入的提示和工具调用过程。"""
    rounds: list[list[str]] = []
    for message in messages:
        role = message.get("role")
        text = plain_text(message.get("content")) if role in ("user", "assistant") else ""
        if role == "user" or not rounds:
            rounds.append([])
        if text:
            text = text.replace("\n", " ")
            icon = "👤" if role == "user" else "🤖"
            rounds[-1].append(f"{icon}: {text[:MAX_LINE] + '...' if len(text) > MAX_LINE else text}")
    return [line for group in reversed(rounds) for line in group]


async def history(context: Any, event: Any, page: int = 1) -> str:
    umo = event.unified_msg_origin
    locale = await context.get_locale(umo)
    manager = context.conversation_manager
    cid = await manager.get_curr_conversation_id(umo)
    if not cid:
        return translate("conv.no_history", locale)
    conversation = await manager.get_conversation(umo, cid)
    try:
        lines = _history_lines(load_history(conversation.history)) if conversation else []
    except (ValueError, TypeError):
        return translate("conv.history_broken", locale)
    if not lines:
        return translate("conv.no_history", locale)
    total = (len(lines) + PAGE_SIZE - 1) // PAGE_SIZE
    page = max(1, min(page, total))
    parts = [
        translate("conv.history_header", locale), *lines[(page - 1) * PAGE_SIZE : page * PAGE_SIZE], "",
        translate("conv.page", locale, page=page, total=total),
    ]
    if total > 1:
        parts.append(translate("conv.history_tip", locale, p=command_prefix(context, event.unified_msg_origin)))
    return "\n".join(parts)


async def conversation_list(context: Any, event: Any, page: int = 1) -> str:
    umo = event.unified_msg_origin
    locale = await context.get_locale(umo)
    if agent_runtime(context.get_config(umo=umo)) in THIRD_PARTY_SESSION_KEYS:
        return translate("conv.list_unsupported", locale, runners=THIRD_PARTY_NAMES)

    manager = context.conversation_manager
    conversations = await manager.get_conversations(umo)
    total = (len(conversations) + PAGE_SIZE - 1) // PAGE_SIZE
    page = max(1, min(page, total))
    start = (page - 1) * PAGE_SIZE
    untitled = translate("conv.new_title", locale)

    # AstrBot 的人格按会话保存，不区分对话，所以每个对话生效的都是同一个
    persona = await current_persona_name(context, event, locale)
    parts = [translate("conv.list_header", locale)]
    for index, conv in enumerate(conversations[start : start + PAGE_SIZE], start + 1):
        updated = datetime.fromtimestamp(conv.updated_at).strftime("%m-%d %H:%M")
        parts.append(translate(
            "conv.list_item", locale, index=index, title=conv.title or untitled, cid=conv.cid[:4],
            persona=persona, updated=updated))
    if not conversations:
        parts.append(translate("conv.list_empty", locale))
    parts.append(translate("conv.list_separator", locale))

    cid = await manager.get_curr_conversation_id(umo)
    if cid:
        title = next((conv.title for conv in conversations if conv.cid == cid), None) or untitled
        parts.append(translate("conv.current", locale, title=title, cid=cid[:4]))
    else:
        parts.append(translate("conv.current_none", locale))
    parts.append(translate("conv.current_persona", locale, name=persona))
    if not event.get_group_id():
        scope = "conv.isolation_private"
    else:
        scope = "conv.isolation_personal" if is_isolated(context, event) else "conv.isolation_group"
    parts.append(translate(scope, locale))
    if total:
        parts.append("\n" + translate("conv.page", locale, page=page, total=total))
    if total > 1:
        parts.append("\n" + translate("conv.list_tip", locale, p=command_prefix(context, event.unified_msg_origin)))
    return "".join(parts)


async def switch(context: Any, event: Any, index: Any = None) -> str:
    umo = event.unified_msg_origin
    locale = await context.get_locale(umo)
    if index is None:
        return translate("conv.switch_usage", locale, p=command_prefix(context, event.unified_msg_origin), new=new_command())
    conversations = await context.conversation_manager.get_conversations(umo)
    if not 1 <= index <= len(conversations):
        return translate("conv.switch_index_error", locale, p=command_prefix(context, event.unified_msg_origin))
    target = conversations[index - 1]
    active_event_registry.stop_all(umo, exclude=event)
    await context.conversation_manager.switch_conversation(umo, target.cid)
    title = target.title or translate("conv.new_title", locale)
    return translate("conv.switch_done", locale, title=title, cid=target.cid[:4])


async def rename(context: Any, event: Any, name: str) -> str:
    umo = event.unified_msg_origin
    locale = await context.get_locale(umo)
    name = name.strip()
    if not name:
        return translate("conv.rename_usage", locale, p=command_prefix(context, event.unified_msg_origin))
    cid = await context.conversation_manager.get_curr_conversation_id(umo)
    if not cid:
        return translate("conv.no_active", locale, p=command_prefix(context, event.unified_msg_origin), new=new_command())
    await context.conversation_manager.update_conversation(umo, cid, title=name)
    return translate("conv.rename_done", locale)


async def delete(context: Any, event: Any) -> str:
    umo = event.unified_msg_origin
    locale = await context.get_locale(umo)
    runtime = agent_runtime(context.get_config(umo=umo))
    if runtime in THIRD_PARTY_SESSION_KEYS:
        active_event_registry.stop_all(umo, exclude=event)
        if not await clear_runner_state(context, umo, runtime):
            return translate("conv.del_cleanup_incomplete", locale, p=command_prefix(context, event.unified_msg_origin))
        _clean_group_context(event)
        return translate("conv.del_reset_done", locale)

    cid = await context.conversation_manager.get_curr_conversation_id(umo)
    if not cid:
        return translate("conv.no_active", locale, p=command_prefix(context, event.unified_msg_origin), new=new_command())
    active_event_registry.stop_all(umo, exclude=event)
    await context.conversation_manager.delete_conversation(umo, cid)
    _clean_group_context(event)
    return translate("conv.del_done", locale, p=command_prefix(context, event.unified_msg_origin), new=new_command())
