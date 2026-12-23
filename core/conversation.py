"""对话的查看、切换、重命名、删除，以及为其他群新建对话。每个函数返回要回复的文字。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from astrbot.core.platform.astr_message_event import MessageSession
from astrbot.core.platform.message_type import MessageType
from astrbot.core.utils.active_event_registry import active_event_registry

from .i18n import translate
from .persona import current_persona_name
from .rewind import load_history, plain_text
from .runner import THIRD_PARTY_NAMES, THIRD_PARTY_SESSION_KEYS, agent_runtime, clear_runner_state

PAGE_SIZE = 6
MAX_LINE = 150


def _clean_group_context(event: Any) -> None:
    """让 AstrBot 顺便清掉群聊的临时上下文。"""
    event.set_extra("_clean_group_context_session", True)


def _is_isolated(context: Any, event: Any) -> bool:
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
    lines = _history_lines(load_history(conversation.history)) if conversation else []
    if not lines:
        return translate("conv.no_history", locale)
    total = (len(lines) + PAGE_SIZE - 1) // PAGE_SIZE
    page = max(1, min(page, total))
    parts = [
        translate("conv.history_header", locale), *lines[(page - 1) * PAGE_SIZE : page * PAGE_SIZE], "",
        translate("conv.page", locale, page=page, total=total),
    ]
    if total > 1:
        parts.append(translate("conv.history_tip", locale))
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

    parts = [translate("conv.list_header", locale)]
    for index, conv in enumerate(conversations[start : start + PAGE_SIZE], start + 1):
        updated = datetime.fromtimestamp(conv.updated_at).strftime("%m-%d %H:%M")
        parts.append(translate(
            "conv.list_item", locale, index=index, title=conv.title or untitled, cid=conv.cid[:4], updated=updated))
    if not conversations:
        parts.append(translate("conv.list_empty", locale))
    parts.append(translate("conv.list_separator", locale))

    cid = await manager.get_curr_conversation_id(umo)
    if cid:
        title = next((conv.title for conv in conversations if conv.cid == cid), None) or untitled
        parts.append(translate("conv.current", locale, title=title, cid=cid[:4]))
    else:
        parts.append(translate("conv.current_none", locale))
    parts.append(translate("conv.current_persona", locale, name=await current_persona_name(context, event, locale)))
    scope = "conv.isolation_personal" if _is_isolated(context, event) else "conv.isolation_group"
    parts.append(translate(scope, locale))
    if total:
        parts.append("\n" + translate("conv.page", locale, page=page, total=total))
    if total > 1:
        parts.append("\n" + translate("conv.list_tip", locale))
    return "".join(parts)


async def new_group_conversation(context: Any, event: Any, group_id: str) -> str:
    locale = await context.get_locale(event.unified_msg_origin)
    group_id = group_id.strip()
    if not group_id:
        return translate("conv.groupnew_usage", locale)
    umo = str(MessageSession(
        platform_name=event.get_platform_id(), message_type=MessageType.GROUP_MESSAGE, session_id=group_id))
    runtime = agent_runtime(context.get_config(umo=umo))
    active_event_registry.stop_all(umo, exclude=event)

    manager = context.conversation_manager
    old_cid = await manager.get_curr_conversation_id(umo)
    old = await manager.get_conversation(umo, old_cid) if old_cid else None
    cid = await manager.new_conversation(umo, event.get_platform_id(), persona_id=old.persona_id if old else None)
    cleaned = await clear_runner_state(context, umo, runtime)
    if umo == event.unified_msg_origin:
        _clean_group_context(event)
    text = translate(
        "conv.groupnew_done", locale, session=umo, title=translate("conv.new_title", locale),
        cid=cid[:4] if cleaned else cid)
    return text if cleaned else text + "\n" + translate("conv.groupnew_cleanup_incomplete", locale)


async def switch(context: Any, event: Any, index: Any = None) -> str:
    umo = event.unified_msg_origin
    locale = await context.get_locale(umo)
    if index is None:
        return translate("conv.switch_usage", locale)
    conversations = await context.conversation_manager.get_conversations(umo)
    if not 1 <= index <= len(conversations):
        return translate("conv.switch_index_error", locale)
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
        return translate("conv.rename_usage", locale)
    cid = await context.conversation_manager.get_curr_conversation_id(umo)
    if not cid:
        return translate("conv.no_active", locale)
    await context.conversation_manager.update_conversation(umo, cid, title=name)
    return translate("conv.rename_done", locale)


async def delete(context: Any, event: Any) -> str:
    umo = event.unified_msg_origin
    locale = await context.get_locale(umo)
    runtime = agent_runtime(context.get_config(umo=umo))
    if runtime in THIRD_PARTY_SESSION_KEYS:
        active_event_registry.stop_all(umo, exclude=event)
        if not await clear_runner_state(context, umo, runtime):
            return translate("conv.del_cleanup_incomplete", locale)
        _clean_group_context(event)
        return translate("conv.del_reset_done", locale)

    cid = await context.conversation_manager.get_curr_conversation_id(umo)
    if not cid:
        return translate("conv.no_active", locale)
    active_event_registry.stop_all(umo, exclude=event)
    await context.conversation_manager.delete_conversation(umo, cid)
    _clean_group_context(event)
    return translate("conv.del_done", locale)
