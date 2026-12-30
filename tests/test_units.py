"""回退的纯逻辑测试，不需要网络。"""

import asyncio
import json
from pathlib import Path

import pytest

from astrbot_plugin_chat_manager.core import rewind

PLUGIN_DIR = Path(__file__).resolve().parent.parent


def render_like_service(tmpl, data):
    """模拟渲染入口加渲染服务：入口包一层 autoescape，服务端用不自动转义的沙箱 Jinja2。"""
    from jinja2.sandbox import SandboxedEnvironment

    return SandboxedEnvironment().from_string(f"{{% autoescape true %}}{tmpl}{{% endautoescape %}}").render(data)


def test_rewind_helpers():
    assert rewind.parse_rounds("") == 1
    assert rewind.parse_rounds(" 3 ") == 3
    assert rewind.parse_rounds("0") is None and rewind.parse_rounds("11") is None
    assert rewind.parse_rounds("x") is None
    history = [{"role": "user"}, {"role": "assistant"}, {"role": "user"}, {"role": "user"}]
    assert rewind.split_rounds(history, 2) == (history[:2], history[2:])
    assert rewind.split_rounds(history, 4) is None
    assert rewind.load_history(json.dumps(json.dumps(history))) == history
    assert rewind.load_history("") == []
    with pytest.raises(ValueError):
        rewind.load_history('{"a": 1}')


def test_rewind_preview_hides_injected_context():
    messages = [
        {"role": "user", "content": [
            {"type": "text", "text": "记住数字 42"},
            {"type": "text", "text": "<system_reminder>User ID: u, Nickname: n</system_reminder>"},
        ]},
        {"role": "assistant", "content": "明白"},
        {"role": "user", "content": "问题<system_reminder>Current datetime: x</system_reminder>"},
    ]
    text = rewind.preview(messages)
    assert "system_reminder" not in text
    assert "👤: 记住数字 42" in text and "🤖: 明白" in text and "👤: 问题" in text


def test_rewind_handles_conversation_conflict_and_preserves_backup():
    from astrbot_plugin_chat_manager.core.rewind import CONFLICT_MESSAGE, ConversationConflictError, Rewinder

    class ConflictConv:
        def __init__(self, cid, history):
            self.cid = cid
            self.history = history

    orig_history = json.dumps([
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "u2"},
        {"role": "assistant", "content": "a2"},
    ])

    class ConflictMgr:
        def __init__(self):
            self.convs = {"c1": ConflictConv("c1", orig_history)}
            self.curr = "c1"
            self.deleted = []
            self.switched = []

        async def get_curr_conversation_id(self, umo):
            return self.curr

        async def get_conversation(self, umo, cid):
            return self.convs.get(cid)

        async def new_conversation(self, umo, **kwargs):
            self.convs["c2"] = ConflictConv("c2", "[]")
            self.curr = "c2"
            return "c2"

        async def add_message_pair(self, cid, user_message, assistant_message):
            raise ConversationConflictError("busy")

        async def switch_conversation(self, umo, cid):
            self.switched.append(cid)
            if cid == "c1" and self.curr == "c2_restore":
                raise ConversationConflictError("busy")
            self.curr = cid

        async def delete_conversation(self, umo, cid=None):
            self.deleted.append(cid)
            self.convs.pop(cid, None)

    mgr = ConflictMgr()
    rewinder = Rewinder()
    # 回放阶段冲突时返回提示，并自动切回原对话、清理半成品新对话
    assert asyncio.run(rewinder.rewind(mgr, "qq:Private:1", 1, "/")) == CONFLICT_MESSAGE
    assert mgr.curr == "c1" and "c2" in mgr.deleted

    # 恢复阶段切回原对话冲突时保留备份
    mgr.convs["c2_restore"] = ConflictConv("c2_restore", "[]")
    mgr.curr = "c2_restore"
    rewinder.backups["qq:Private:1"] = rewind.Backup(
        "c2_restore", [{"role": "user", "content": "u2"}], 1, original_cid="c1"
    )
    assert asyncio.run(rewinder.restore(mgr, "qq:Private:1")) == CONFLICT_MESSAGE
    assert "qq:Private:1" in rewinder.backups


def test_rewind_extract_replay_turns_and_no_update_conversation():
    turns = rewind.extract_replay_turns([
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "1"}]},
        {"role": "tool", "content": "ok"},
        {"role": "assistant", "content": "done"},
        {"role": "user", "content": "unfinished"},
    ])
    assert turns == [
        ({"role": "user", "content": "hi"}, {"role": "assistant", "content": "done"}),
        ({"role": "user", "content": "unfinished"}, None),
    ]
    # 守卫：源码中不得再调用 update_conversation 改写对话历史
    src = (PLUGIN_DIR / "core" / "rewind.py").read_text(encoding="utf-8")
    assert "update_conversation" not in src
