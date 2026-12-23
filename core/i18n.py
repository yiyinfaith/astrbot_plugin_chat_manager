"""指令回复的中英文文案，语言跟随 AstrBot 的「系统语言」。"""

from __future__ import annotations

MESSAGES: dict[str, dict[str, str]] = {
    "zh-CN": {
        "none_value": "无",
        "llm.usage": "用法：/大模型开关 切换当前会话的大模型聊天；/大模型开关 恢复默认 跟随配置文件",
        "llm.inherit_done": "已恢复默认，大模型聊天跟随配置文件的设置。",
        "llm.on": "已为当前会话开启大模型聊天。",
        "llm.off": "已为当前会话关闭大模型聊天。",
        "conv.history_header": "当前对话的历史记录：",
        "conv.no_history": "无历史记录",
        "conv.page": "第 {page} 页 | 共 {total} 页",
        "conv.history_tip": "*输入 /历史记录 2 跳转到第 2 页",
        "conv.list_unsupported": "使用 {runners} 时不支持对话列表。",
        "conv.list_header": "对话列表：\n---\n",
        "conv.new_title": "新对话",
        "conv.list_empty": "暂无对话。\n",
        "conv.list_item": "{index}. {title}({cid})\n  上次更新: {updated}\n",
        "conv.list_separator": "---\n",
        "conv.current": "当前对话: {title}({cid})",
        "conv.current_none": "当前对话: 无",
        "conv.current_persona": "\n当前人格: {name}",
        "conv.isolation_personal": "\n会话隔离粒度: 个人",
        "conv.isolation_group": "\n会话隔离粒度: 群聊",
        "conv.list_tip": "*输入 /对话列表 2 跳转到第 2 页",
        "conv.groupnew_usage": "用法：/新建群对话 <群号>",
        "conv.groupnew_done": "群聊 {session} 已切换到新对话: {title}({cid})。",
        "conv.groupnew_cleanup_incomplete": "旧 DeerFlow 线程清理未完成，请在目标群发送 /删除对话 重试。",
        "conv.switch_usage": "用法：/切换对话 <序号>。发送 /对话列表 查看序号，/new 新建对话",
        "conv.switch_index_error": "对话序号错误，请发送 /对话列表 查看",
        "conv.switch_done": "已切换到对话: {title}({cid})。",
        "conv.rename_usage": "用法：/重命名对话 <新名称>",
        "conv.rename_done": "重命名对话成功。",
        "conv.no_active": "当前没有对话，请用 /切换对话 <序号> 切换或 /new 新建。",
        "conv.del_reset_done": "重置对话成功。",
        "conv.del_cleanup_incomplete": "DeerFlow 线程清理未完成，请再发一次 /删除对话 重试。",
        "conv.del_done": "已删除当前对话。用 /切换对话 <序号> 切换到其他对话，或 /new 新建。",
        "persona.help": (
            "当前会话的人格: {current}\n默认人格: {default}\n\n"
            "/人格 列表：查看所有人格\n"
            "/人格 <名称>：切换人格\n"
            "/人格 查看 <名称>：查看人格内容\n"
            "/人格 取消：不使用人格\n"
            "/人格 恢复默认：跟随配置文件的默认人格"
        ),
        "persona.name_override": "{name}（本会话单独设置）",
        "persona.list_header": "📂 人格列表：\n",
        "persona.list_count": "\n共 {count} 个人格",
        "persona.list_tip": "*发送 /人格 <名称> 切换，/人格 查看 <名称> 查看内容",
        "persona.view_usage": "用法：/人格 查看 <名称>",
        "persona.view_detail": "人格 {name} 的内容：\n{prompt}",
        "persona.view_missing": "人格 {name} 不存在",
        "persona.unset_done": "已取消人格。",
        "persona.inherit_done": "已恢复默认，跟随配置文件的默认人格。",
        "persona.set_done": "人格切换成功。想避免之前的对话影响新人格，可以发送 /reset 清空上下文。",
        "persona.not_found": "没有这个人格，发送 /人格 列表 查看所有人格。",
    },
    "en-US": {
        "none_value": "None",
        "llm.usage": "Usage: /llm toggles LLM chat for this session; /llm --inherit follows the profile setting",
        "llm.inherit_done": "LLM chat now follows the profile setting again.",
        "llm.on": "LLM chat is now enabled for the current session.",
        "llm.off": "LLM chat is now disabled for the current session.",
        "conv.history_header": "Current conversation history:",
        "conv.no_history": "No history",
        "conv.page": "Page {page} of {total}",
        "conv.history_tip": "*Enter /history 2 to jump to page 2",
        "conv.list_unsupported": "The conversation list is not supported for {runners}.",
        "conv.list_header": "Conversations:\n---\n",
        "conv.new_title": "New conversation",
        "conv.list_empty": "No conversations.\n",
        "conv.list_item": "{index}. {title}({cid})\n  Last updated: {updated}\n",
        "conv.list_separator": "---\n",
        "conv.current": "Current conversation: {title}({cid})",
        "conv.current_none": "Current conversation: none",
        "conv.current_persona": "\nCurrent persona: {name}",
        "conv.isolation_personal": "\nSession isolation: per user",
        "conv.isolation_group": "\nSession isolation: per group",
        "conv.list_tip": "*Enter /ls 2 to jump to page 2",
        "conv.groupnew_usage": "Usage: /groupnew <group ID>",
        "conv.groupnew_done": "Group {session} has switched to a new conversation: {title}({cid}).",
        "conv.groupnew_cleanup_incomplete": "Cleanup of old DeerFlow threads is incomplete. Run /del in the target group to retry.",
        "conv.switch_usage": "Usage: /switch <index>. /ls lists conversations and /new creates one",
        "conv.switch_index_error": "Invalid conversation index. Use /ls to list conversations",
        "conv.switch_done": "Switched to conversation: {title}({cid}).",
        "conv.rename_usage": "Usage: /rename <new name>",
        "conv.rename_done": "Conversation renamed.",
        "conv.no_active": "There is no active conversation. Use /switch <index> to switch or /new to create one.",
        "conv.del_reset_done": "Conversation reset.",
        "conv.del_cleanup_incomplete": "DeerFlow thread cleanup is incomplete. Run /del to retry.",
        "conv.del_done": "The current conversation has been deleted. Use /switch <index> to switch to another one or /new to create one.",
        "persona.help": (
            "Current session persona: {current}\nDefault persona: {default}\n\n"
            "/persona list: list personas\n"
            "/persona <name>: switch persona\n"
            "/persona view <name>: show a persona\n"
            "/persona unset: use no persona\n"
            "/persona --inherit: follow the profile default"
        ),
        "persona.name_override": "{name} (session override)",
        "persona.list_header": "📂 Personas:\n",
        "persona.list_count": "\n{count} personas in total",
        "persona.list_tip": "*Use /persona <name> to switch and /persona view <name> to view one",
        "persona.view_usage": "Usage: /persona view <name>",
        "persona.view_detail": "Persona {name}:\n{prompt}",
        "persona.view_missing": "Persona {name} does not exist",
        "persona.unset_done": "Persona cleared.",
        "persona.inherit_done": "The persona now follows the profile default again.",
        "persona.set_done": "Persona switched. Use /reset to clear the context if you do not want earlier messages to affect it.",
        "persona.not_found": "That persona does not exist. Use /persona list to see all personas.",
    },
}


def translate(key: str, locale: str, **params: object) -> str:
    return MESSAGES.get(locale, MESSAGES["zh-CN"])[key].format(**params)
