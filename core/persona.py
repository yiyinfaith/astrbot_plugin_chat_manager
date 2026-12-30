"""查看和切换当前会话的人格。"""

from __future__ import annotations

from typing import Any

from astrbot.core.session_overrides import get_overrides, update_overrides

from .common import command_prefix, reset_commands
from .i18n import translate
from .runner import agent_runtime, profile_config

NO_PERSONA = "[%None]"
ASTRBOT_PATH = "agent.config.persona.persona_id"
THIRD_PARTY_PATH = "agent.config.persona_id"

INHERIT_WORDS = {"默认", "--inherit"}


def _display(persona_id: str | None, locale: str) -> str:
    return translate("none_value", locale) if not persona_id or persona_id == NO_PERSONA else str(persona_id)


async def current_persona_name(context: Any, event: Any, locale: str) -> str:
    selected = await context.persona_manager.resolve_selected_persona(
        umo=event.unified_msg_origin, platform_name=event.get_platform_name())
    return _display(selected[0], locale)


async def described_persona(context: Any, event: Any, locale: str) -> str:
    """当前人格的名称，本会话单独设置过时会注明。"""
    name = await current_persona_name(context, event, locale)
    overrides = await get_overrides(event.unified_msg_origin)
    if ASTRBOT_PATH in overrides or THIRD_PARTY_PATH in overrides:
        return translate("persona.name_override", locale, name=name)
    return name


def _profile_default(context: Any, umo: str) -> str | None:
    """配置文件里的默认人格，不含当前会话的单独设置。"""
    profile = profile_config(context, umo)
    config = (profile.get("agent") or {}).get("config") or {}
    if agent_runtime(profile) == "astrbot":
        config = config.get("persona") or {}
    return config.get("persona_id", "default")


def _folder_lines(folders: list[dict], personas: list[Any], depth: int = 0) -> list[str]:
    lines = []
    for folder in folders:
        lines.append(f"{'│ ' * depth}├ 📁 {folder['name']}/")
        lines += [
            f"{'│ ' * (depth + 1)}├ 👤 {item.persona_id}" for item in personas if item.folder_id == folder["folder_id"]
        ]
        lines += _folder_lines(folder.get("children") or [], personas, depth + 1)
    return lines


def _folder_ids(folders: list[dict]) -> set[str]:
    return {folder["folder_id"] for folder in folders}.union(
        *(_folder_ids(folder.get("children") or []) for folder in folders))


async def persona_list(context: Any, event: Any) -> str:
    locale = await context.get_locale(event.unified_msg_origin)
    manager = context.persona_manager
    personas = list(manager.personas)
    folders = await manager.get_folder_tree()
    lines = _folder_lines(folders, personas)
    known = _folder_ids(folders)
    # 文件夹已不存在的人格也列在最外层，免得漏掉
    root = [f"👤 {item.persona_id}" for item in personas if item.folder_id not in known]
    if lines and root:
        lines.append("")
    return "\n".join([
        translate("persona.list_header", locale), *lines, *root,
        translate("persona.list_count", locale, count=len(personas)),
        translate("persona.list_tip", locale, p=command_prefix(context, event.unified_msg_origin)),
    ])


async def _select(context: Any, umo: str, persona_id: str | None) -> None:
    """设置本会话的人格；None 表示去掉单独设置，恢复配置文件的默认人格。"""
    if persona_id is None:
        changes = {ASTRBOT_PATH: None, THIRD_PARTY_PATH: None}
    else:
        is_astrbot = agent_runtime(context.get_config(umo=umo)) == "astrbot"
        changes = {ASTRBOT_PATH if is_astrbot else THIRD_PARTY_PATH: persona_id}
    await update_overrides(umo, changes)


async def view(context: Any, event: Any, name: str) -> str:
    locale = await context.get_locale(event.unified_msg_origin)
    name = name.strip()
    if not name:
        return translate("persona.view_usage", locale, p=command_prefix(context, event.unified_msg_origin))
    found = context.persona_manager.get_persona_v3_by_id(name)
    if not found:
        return translate("persona.view_missing", locale, name=name)
    return translate("persona.view_detail", locale, name=name, prompt=found["prompt"])


async def unset(context: Any, event: Any) -> str:
    umo = event.unified_msg_origin
    await _select(context, umo, NO_PERSONA)
    return translate("persona.unset_done", await context.get_locale(umo))


async def persona(context: Any, event: Any, name: str) -> str:
    """没有参数时显示当前人格和用法；「默认」去掉本会话的单独设置，其余按名称切换。"""
    umo = event.unified_msg_origin
    locale = await context.get_locale(umo)
    name = name.strip()
    if not name:
        return translate(
            "persona.help", locale, p=command_prefix(context, umo),
            current=await described_persona(context, event, locale),
            default=_display(_profile_default(context, umo), locale))
    if name in INHERIT_WORDS:
        await _select(context, umo, None)
        return translate("persona.inherit_done", locale)
    if not context.persona_manager.get_persona_v3_by_id(name):
        return translate("persona.not_found", locale, p=command_prefix(context, umo))
    await _select(context, umo, name)
    text = translate("persona.set_done", locale)
    prefix = command_prefix(context, umo)
    commands = translate("or", locale).join(prefix + item for item in reset_commands())
    return text + translate("persona.reset_tip", locale, commands=commands) if commands else text
