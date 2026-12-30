"""在真实 AstrBot 环境里检查注册的指令和各条指令的回复。"""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

PLUGIN_DIR = Path(__file__).resolve().parent.parent
COMMANDS = {
    "对话列表": "ls", "切换对话": "switch", "重命名对话": "rename", "删除对话": "del", "历史对话": "history",
    "回退": None, "取消回退": None, "对话状态": "context", "压缩": "compact",
    "人格": "persona", "人格列表": "personas", "查看人格": "personaview", "取消人格": "personaunset",
    "模型开关": "llm",
}


class FakeContext:
    def __init__(self):
        self.conversation_manager = FakeConvMgr()
        self.locale = "zh-CN"
        self.config = {
            "agent": {"runtime": "astrbot", "config": {}}, "platform_settings": {"unique_session": False},
            "wake_prefix": ["/"],
        }

    def get_config(self, umo=None):
        return self.config

    async def get_locale(self, umo=None):
        return self.locale


class FakeEvent:
    def __init__(self, text="", *, group_id="g1", sender="10001", platform="test"):
        self.message_str = text
        self.unified_msg_origin = f"{platform}:GroupMessage:{group_id}"
        self.group_id, self.sender, self.platform = group_id, sender, platform
        self.extras = {}

    def get_sender_id(self):
        return self.sender

    def get_group_id(self):
        return self.group_id

    def get_platform_name(self):
        return self.platform

    def get_platform_id(self):
        return self.platform

    def get_extra(self, key, default=None):
        return self.extras.get(key, default)

    def set_extra(self, key, value):
        self.extras[key] = value

    def plain_result(self, text):
        return PlainResult(("plain", text))

    def image_result(self, path):
        return ("image", path)


class PlainResult(tuple):
    def use_t2i(self, value):
        return self


@pytest.fixture(scope="module")
def main_module():
    from astrbot_plugin_chat_manager import main

    return main


@pytest.fixture
def plugin(main_module):
    return main_module.ChatManagerPlugin(FakeContext())


class FakeConversation:
    def __init__(self, cid, history, *, platform_id="aiocqhttp", title=None, persona_id=None):
        self.cid = cid
        self.history = history
        self.platform_id = platform_id
        self.title = title
        self.persona_id = persona_id


class FakeConvMgr:
    def __init__(self):
        self.conversations = {}
        self.curr = {}
        self._seq = 1

    async def get_curr_conversation_id(self, umo):
        cid = self.curr.get(umo)
        if cid and cid in self.conversations:
            return cid
        return "c1" if "c1" in self.conversations else None

    async def get_conversation(self, umo, cid):
        return self.conversations.get(cid)

    async def new_conversation(self, umo, platform_id=None, content=None, title=None, persona_id=None):
        assert content is None, "回退必须通过 add_message_pair/append_message 写入，不得直接传 content 改写历史"
        self._seq += 1
        cid = f"c{self._seq}"
        self.conversations[cid] = FakeConversation(
            cid, "[]", platform_id=platform_id or "aiocqhttp", title=title, persona_id=persona_id
        )
        self.curr[umo] = cid
        return cid

    async def switch_conversation(self, umo, cid):
        if cid not in self.conversations:
            raise ValueError("not found")
        self.curr[umo] = cid

    async def delete_conversation(self, umo, cid=None):
        target = cid or self.curr.get(umo)
        if target:
            self.conversations.pop(target, None)
            if self.curr.get(umo) == target:
                self.curr.pop(umo, None)

    async def add_message_pair(self, cid, user_message, assistant_message):
        conv = self.conversations[cid]
        items = json.loads(conv.history)
        items.extend([user_message, assistant_message])
        conv.history = json.dumps(items, ensure_ascii=False)

    async def append_message(self, content, *, cid, message_id=None):
        conv = self.conversations[cid]
        items = json.loads(conv.history)
        items.append({"role": "user", "content": content})
        conv.history = json.dumps(items, ensure_ascii=False)
        return message_id or f"msg_{len(items)}"

    async def update_conversation(self, *args, **kwargs):
        raise AssertionError("禁止调用 update_conversation 改写对话历史")


async def collect(gen):
    return [item async for item in gen]


def run(coro):
    return asyncio.run(coro)


def _conversation(plugin, history):
    mgr = plugin.context.conversation_manager
    umo = FakeEvent("").unified_msg_origin
    mgr.conversations["c1"] = FakeConversation("c1", json.dumps(history, ensure_ascii=False))
    mgr.curr[umo] = "c1"

    def current():
        cid = run(mgr.get_curr_conversation_id(umo))
        return json.loads(mgr.conversations[cid].history) if cid and cid in mgr.conversations else []

    return current


def test_rewind_and_cancel(plugin):
    history = [
        {"role": "user", "content": "问题1"}, {"role": "assistant", "content": "回复1"},
        {"role": "user", "content": [{"type": "text", "text": "问题2"}]},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "t"}]},
        {"role": "tool", "content": "结果"}, {"role": "assistant", "content": "回复2"},
        {"role": "user", "content": "被停止的问题3"},
    ]
    current = _conversation(plugin, history)
    mgr = plugin.context.conversation_manager
    out = run(collect(plugin.rewind_cmd(FakeEvent("回退"))))[0][1]
    assert "已回退 1 轮" in out and "被停止的问题3" in out and "[未完成/已停止]" in out
    # 回退后的新对话仅包含合规的 user/assistant 轮次（无悬挂 tool_calls/tool）
    assert current() == [
        {"role": "user", "content": "问题1"}, {"role": "assistant", "content": "回复1"},
        {"role": "user", "content": [{"type": "text", "text": "问题2"}]},
        {"role": "assistant", "content": "回复2"},
    ]
    out = run(collect(plugin.rewind_cmd(FakeEvent("回退 1"))))[0][1]
    assert "问题2" in out and "回复2" in out
    assert current() == history[:2]
    # 连续回退会清理中间临时分支，只保留原对话 c1 + 当前回退分支
    assert len(mgr.conversations) == 2 and "c1" in mgr.conversations
    assert "无法回退 5 轮" in run(collect(plugin.rewind_cmd(FakeEvent("回退 5"))))[0][1]
    assert "1-10" in run(collect(plugin.rewind_cmd(FakeEvent("回退 11"))))[0][1]
    assert "1-10" in run(collect(plugin.rewind_cmd(FakeEvent("回退 abc"))))[0][1]
    # 英文 cancel 参数已删除，不再触发恢复
    assert "/取消回退" in run(collect(plugin.rewind_cmd(FakeEvent("回退 cancel"))))[0][1]
    assert current() == history[:2]
    # 两次回退累加，一次切回原封不动的原对话（含完整工具调用记录）并清理临时分支
    assert "已恢复 2 轮" in run(collect(plugin.cancel_rewind(FakeEvent("取消回退"))))[0][1]
    assert current() == history
    assert list(mgr.conversations.keys()) == ["c1"]
    assert "没有可恢复" in run(collect(plugin.cancel_rewind(FakeEvent("取消回退"))))[0][1]


def test_double_serialized_history_and_cancel_alias(plugin):
    history = [{"role": "user", "content": "问"}, {"role": "assistant", "content": "答"}]
    mgr = plugin.context.conversation_manager
    umo = FakeEvent("").unified_msg_origin
    mgr.conversations["c1"] = FakeConversation("c1", json.dumps(json.dumps(history)))
    mgr.curr[umo] = "c1"
    assert "已回退 1 轮" in run(collect(plugin.rewind_cmd(FakeEvent("回退"))))[0][1]
    assert "已恢复 1 轮" in run(collect(plugin.cancel_rewind(FakeEvent("取消回退"))))[0][1]
    assert json.loads(json.loads(mgr.conversations["c1"].history)) == history


def test_new_llm_request_invalidates_rewind(plugin):
    history = [{"role": "user", "content": "问"}, {"role": "assistant", "content": "答"}]
    current = _conversation(plugin, history)
    mgr = plugin.context.conversation_manager
    run(collect(plugin.rewind_cmd(FakeEvent("回退"))))
    assert current() == []
    assert "c1" in mgr.conversations

    class Req:
        system_prompt = ""
        func_tool = None

    run(plugin.on_llm_request(FakeEvent("新问题"), Req()))
    # 新对话后旧分支 c1 已被顺手清理，只留当前分支
    assert "c1" not in mgr.conversations and len(mgr.conversations) == 1
    assert "没有可恢复" in run(collect(plugin.cancel_rewind(FakeEvent("取消回退"))))[0][1]


def test_rewind_without_conversation(plugin):
    assert "当前没有对话" in run(collect(plugin.rewind_cmd(FakeEvent("回退"))))[0][1]


# ---------------------------------------------------------------- 压缩与对话状态

COMPACT_UMO = "aiocqhttp:GroupMessage:1"


def _long_history(rounds=12):
    history = []
    for i in range(rounds):
        history += [
            {"role": "user", "content": [{"type": "text", "text": f"第{i}个问题" + "很长的内容" * 60}]},
            {"role": "assistant", "content": f"第{i}个回答" + "详细的解释" * 60},
        ]
    return history


def _compact_env(main_module, plugin, tmp_path, monkeypatch, *, reply="这是摘要", history=None, config=None, hook=None):
    import datetime
    import types

    from astrbot.core.agent.message import Message, TextPart
    from astrbot.core.conversation_mgr import ConversationManager
    from astrbot.core.db.po import ChatRequestStat
    from astrbot.core.db.sqlite import SQLiteDatabase
    from astrbot.core.provider import Provider
    from astrbot.core.provider.entities import LLMResponse, TokenUsage

    class FakeProvider(Provider):
        def __init__(self, pid, model):
            self.provider_config = {"id": pid}
            self.model_name = model
            self.calls = []

        def get_model(self):
            return self.model_name

        def get_current_key(self):
            return ""

        def set_key(self, key):
            pass

        async def get_models(self):
            return []

        async def text_chat(self, **kwargs):
            self.calls.append(kwargs)
            if kwargs.get("prompt"):  # 压缩后的实测请求
                if isinstance(env.measured, Exception):
                    raise env.measured
                return LLMResponse(role="assistant", completion_text="1",
                                   usage=TokenUsage(input_other=env.measured, output=1))
            if hook:
                await hook(env)
            if isinstance(reply, Exception):
                raise reply
            return LLMResponse(
                role="assistant", completion_text=reply, usage=TokenUsage(input_other=900, input_cached=100, output=50)
            )

    class Env:
        pass

    env = Env()
    env.measured = 13000
    env.chat, env.summary = FakeProvider("chat", "chat-model"), FakeProvider("summary", "summary-model")
    env.config = config if config is not None else {
        "agent": {"runtime": "astrbot", "config": {"compression": {
            "overflow_strategy": "llm_compress", "provider_id": "summary", "keep_recent_ratio": 0.15}}}}

    async def setup():
        env.db = SQLiteDatabase(str(tmp_path / "t.db"))
        await env.db.initialize()
        env.mgr = ConversationManager(env.db)
        conv = await env.db.create_conversation(
            user_id=COMPACT_UMO, platform_id="aiocqhttp", content=_long_history() if history is None else history)
        env.cid = conv.conversation_id
        env.mgr.session_conversations[COMPACT_UMO] = env.cid
        await env.mgr.update_conversation(COMPACT_UMO, env.cid, token_usage=23000)
        async with env.db.get_db() as session:
            for other in (90000, 12000):  # 以最近一次请求为准：12000 + 缓存 10000
                session.add(ChatRequestStat(
                    created_at=datetime.datetime(2026, 1, 1), provider_id="chat", provider_model="chat-model",
                    conversation_id=env.cid, umo=COMPACT_UMO, status="completed",
                    token_input_other=other, token_input_cached=10000, token_output=500, duration=1.0))
                await session.commit()

    def remember():
        system = Message(role="system", content="人格设定")
        hint = TextPart(text="临时提示").mark_as_temp()
        user = Message(role="user", content=[TextPart(text="正文"), hint])
        plugin.prompts.remember(types.SimpleNamespace(
            context=types.SimpleNamespace(agent_session=types.SimpleNamespace(session_id=env.cid)),
            messages=[system, user, Message(role="assistant", content="答")], tools="工具集"))

    env.remember = remember

    env.setup = setup
    ctx = plugin.context
    ctx.get_config = lambda umo=None: env.config
    ctx.get_provider_by_id = lambda pid: {"summary": env.summary, "chat": env.chat}.get(pid)
    ctx.get_db = lambda: env.db

    async def using(umo=None):
        return env.chat

    ctx.get_using_provider_async = using
    monkeypatch.setattr(main_module.ChatManagerPlugin, "_conversations", lambda self: env.mgr)

    async def send():
        event = FakeEvent("压缩")
        event.unified_msg_origin = COMPACT_UMO
        return (await collect(plugin.compact_cmd(event)))[0][1]

    async def read():
        return await env.mgr.get_conversation(COMPACT_UMO, env.cid)

    env.send, env.read = send, read
    return env


def test_compact_command_compresses_and_reports(main_module, plugin, tmp_path, monkeypatch):
    env = _compact_env(main_module, plugin, tmp_path, monkeypatch)

    async def go():
        await env.setup()
        env.remember()
        plugin.rewinder.backups[COMPACT_UMO] = main_module.rewind.Backup(env.cid, [], 1)
        text = await env.send()
        conv = await env.read()
        return text, json.loads(conv.history), conv.token_usage

    text, history, usage = run(go())
    print(text)
    assert "上下文压缩成功" in text and env.cid[:8] in text and "→" in text and "summary-model" in text
    assert "（缓存）: 100" in text and "（其他）: 900" in text and "输出: 50" in text
    assert "消息数: 24 → " in text
    # 摘要在前，最近的对话原样保留，较早的不再出现
    assert "这是摘要" in str(history[0]["content"]) and len(history) < 24
    assert "第11个回答" in str(history[-1]["content"]) and "第0个问题" not in str(history)
    # 压缩前取最近一次请求的实际输入，压缩后带着人格和工具实测
    assert "上下文 Token变化: 22,000 → 13,000（减少 40.9%）" in text and "估算" not in text
    assert usage == 13000 and len(env.summary.calls) == 1 and len(env.chat.calls) == 1
    probe = env.chat.calls[0]
    assert probe["func_tool"] == "工具集" and probe["model"] == "chat-model"
    assert [p.text for p in probe["extra_user_content_parts"]] == ["临时提示"]
    assert probe["contexts"][0] == {"role": "system", "content": "人格设定"} and len(probe["contexts"]) == len(history) + 1
    assert COMPACT_UMO not in plugin.rewinder.backups


def test_compact_uses_chat_model_when_strategy_has_no_model(main_module, plugin, tmp_path, monkeypatch):
    env = _compact_env(main_module, plugin, tmp_path, monkeypatch, config={
        "agent": {"runtime": "astrbot", "config": {"compression": {"overflow_strategy": "truncate_by_turns"}}}})

    async def go():
        await env.setup()
        return await env.send()

    assert "chat-model" in run(go()) and len(env.chat.calls) == 1


@pytest.mark.parametrize("reply", ["", RuntimeError("boom")])
def test_compact_failure_keeps_history(main_module, plugin, tmp_path, monkeypatch, reply):
    env = _compact_env(main_module, plugin, tmp_path, monkeypatch, reply=reply)

    async def go():
        await env.setup()
        before = (await env.read()).history
        return await env.send(), before == (await env.read()).history

    text, same = run(go())
    assert "压缩失败" in text and same


def test_compact_rejects_empty_short_and_third_party(main_module, plugin, tmp_path, monkeypatch):
    env = _compact_env(main_module, plugin, tmp_path, monkeypatch, history=[
        {"role": "user", "content": "你好"}, {"role": "assistant", "content": "你好呀"}])

    async def go():
        await env.setup()
        before = (await env.read()).history
        short = await env.send()
        assert (await env.read()).history == before
        await env.mgr.update_conversation(COMPACT_UMO, env.cid, history=[])
        empty = await env.send()
        env.config = {"agent": {"runtime": "dify", "config": {}}}
        return short, empty, await env.send()

    short, empty, third = run(go())
    assert "已经很短" in short and "没有内容" in empty and "第三方" in third


def test_compact_does_not_overwrite_concurrent_change(main_module, plugin, tmp_path, monkeypatch):
    async def hook(env):
        await env.mgr.append_message("压缩期间的新消息", cid=env.cid)

    env = _compact_env(main_module, plugin, tmp_path, monkeypatch, hook=hook)

    async def go():
        await env.setup()
        return await env.send(), json.loads((await env.read()).history)

    text, history = run(go())
    assert "发生了变化" in text and len(history) == 25 and history[-1]["content"] == "压缩期间的新消息"


def test_compact_waits_for_running_turn(main_module, plugin, tmp_path, monkeypatch):
    from astrbot.core.utils.session_lock import session_lock_manager

    env = _compact_env(main_module, plugin, tmp_path, monkeypatch)
    monkeypatch.setattr(main_module.compact, "LOCK_WAIT_SECONDS", 0.2)

    async def go():
        await env.setup()
        async with session_lock_manager.acquire_lock(COMPACT_UMO):
            busy = await env.send()
        return busy, await env.send()

    busy, done = run(go())
    assert "正在处理中" in busy and "压缩成功" in done


def _change(text):
    import re

    return tuple(int(x.replace(",", "")) for x in re.search(r"变化: ([\d,]+) → ([\d,]+)", text).groups())


@pytest.mark.parametrize("case", ["no_prompt", "probe_fails"])
def test_compact_tokens_fall_back_to_derived_value(main_module, plugin, tmp_path, monkeypatch, case):
    env = _compact_env(main_module, plugin, tmp_path, monkeypatch)

    async def go():
        await env.setup()
        if case == "probe_fails":
            env.remember()
            env.measured = RuntimeError("boom")
        return await env.send()

    before, after = _change(run(go()))
    assert before == 22000 and 10000 < after < 22000


def test_compact_twice_starts_from_previous_result(main_module, plugin, tmp_path, monkeypatch):
    env = _compact_env(main_module, plugin, tmp_path, monkeypatch, reply="很长的摘要" * 40)

    async def go():
        await env.setup()
        env.remember()
        await env.send()
        env.measured = 12500
        for i in range(3):
            await env.mgr.add_message_pair(env.cid, {"role": "user", "content": "问" * 200},
                                           {"role": "assistant", "content": "答" * 200})
        return await env.send()

    assert _change(run(go())) == (13000, 12500)


def test_prompt_cache_is_bounded(main_module):
    import types

    cache = main_module.compact.PromptCache()
    cache.remember(types.SimpleNamespace())
    for i in range(main_module.compact.MAX_PROMPTS + 5):
        cache.remember(types.SimpleNamespace(
            context=types.SimpleNamespace(agent_session=types.SimpleNamespace(session_id=f"c{i}")), messages=[], tools=None))
    assert cache.get("c0") is None and cache.get(f"c{i}") == (None, None, []) and len(cache._items) == main_module.compact.MAX_PROMPTS


def test_state_context_and_usage(main_module, plugin, tmp_path, monkeypatch):
    from astrbot.core.config.agent_runner import resolve_context_compression_config
    from astrbot.core.utils.llm_metadata import LLM_METADATAS

    # 较新的 AstrBot 没有「丢弃旧对话」的选项，只会自动压缩
    can_truncate = "context_limit_reached_strategy" in resolve_context_compression_config({})
    env = _compact_env(main_module, plugin, tmp_path, monkeypatch)
    env.chat.provider_config["max_context_tokens"] = 100000

    async def is_enabled(context, umo):
        return True

    async def persona(context, event, locale):
        return "猫娘"

    monkeypatch.setattr(main_module.state, "is_enabled", is_enabled)
    monkeypatch.setattr(main_module.state, "described_persona", persona)
    compression = env.config["agent"]["config"]["compression"]

    async def ask():
        event = FakeEvent("对话状态")
        event.unified_msg_origin = COMPACT_UMO
        return (await collect(plugin.state_cmd(event)))[0][1]

    async def go():
        await env.setup()
        first = await ask()
        compression["overflow_strategy"] = "truncate_by_turns"
        env.chat.provider_config["max_context_tokens"] = 25000
        expected = "自动截断: 超过 20,500 时丢弃最早的对话" if can_truncate else "自动压缩: 超过 20,500 时触发"
        assert f"{expected}，下次对话时执行" in await ask()
        compression["overflow_strategy"] = "llm_compress"
        env.chat.provider_config["max_context_tokens"] = 100000
        env.remember()
        await env.send()
        compacted = await ask()
        env.chat.provider_config.pop("max_context_tokens")
        fallback = await ask()
        monkeypatch.setitem(LLM_METADATAS, "chat-model", {"limit": {"context": 0, "output": 0}})
        text = await ask()
        assert "上下文: 13,000（未知模型上限）" in text and "自动压缩" not in text
        history = (await env.read()).history
        await env.mgr.update_conversation(COMPACT_UMO, env.cid, history=[])
        assert "还没有请求记录" in await ask() and "累计用量" in await ask()
        await env.mgr.update_conversation(COMPACT_UMO, env.cid, history=json.loads(history))
        await env.mgr.update_conversation(COMPACT_UMO, env.cid, token_usage=0)
        return first, compacted, fallback, await ask()

    first, compacted, fallback, unknown = run(go())
    assert f"对话: 新对话({env.cid[:4]})\n创建: 20" in first and "· 共 12 轮\n人格: 猫娘\n大模型: 已开启 · chat-model\n" in first
    # 上下文只看最近一次请求（12000 + 缓存 10000）；累计用量是两次请求的总和
    assert first.endswith(
        "上下文: 22,000 / 100,000（22.0%）\n自动压缩: 超过 82,000 时触发，还差 60,000\n"
        "累计用量: 输入 122,000（缓存命中 16.4%）· 输出 1,000")
    assert "上下文: 13,000 / 100,000" in compacted and "/ 128,000" in fallback and "还没有请求记录" in unknown
    assert not any(call.get("prompt") is None for call in env.chat.calls)  # 查看本身不请求模型


# ---------------------------------------------------------------- 注册情况

def _filters(main_module, kind):
    from astrbot.core.star.star_handler import star_handlers_registry

    return {
        handler.handler_name: flt
        for handler in star_handlers_registry.get_handlers_by_module_name(main_module.__name__)
        for flt in handler.event_filters
        if isinstance(flt, kind)
    }


def test_registered_commands(main_module):
    from astrbot.core.star.filter.command import CommandFilter
    from astrbot.core.star.filter.permission import PermissionType, PermissionTypeFilter

    commands = _filters(main_module, CommandFilter)
    assert {f.command_name: next(iter(f.alias), None) for f in commands.values()} == COMMANDS
    permissions = {commands[k].command_name: f.permission_type for k, f in _filters(main_module, PermissionTypeFilter).items()}
    admin = PermissionType.ADMIN
    assert permissions == {
        "人格": admin, "人格列表": admin, "查看人格": admin, "取消人格": admin,
        "模型开关": admin, "删除对话": PermissionType.SHARED_GROUP_ADMIN}


def test_metadata_and_docs(main_module):
    meta = yaml.safe_load((PLUGIN_DIR / "metadata.yaml").read_text(encoding="utf-8"))
    assert meta["display_name"] == "对话管理" and meta["category"] == "utility"
    readme = (PLUGIN_DIR / "README.md").read_text(encoding="utf-8")
    for name, alias in COMMANDS.items():
        assert f"`/{name}" in readme and (not alias or f"`/{alias}`" in readme), name


def test_translations_match():
    import string

    from astrbot_plugin_chat_manager.core.i18n import MESSAGES

    def fields(text):
        return {name for _, name, _, _ in string.Formatter().parse(text) if name}

    zh, en = MESSAGES["zh-CN"], MESSAGES["en-US"]
    assert set(zh) == set(en)
    source = "".join(p.read_text(encoding="utf-8") for p in (PLUGIN_DIR / "core").glob("*.py") if p.name != "i18n.py")
    for key in zh:
        assert fields(zh[key]) == fields(en[key]), key
        assert f'"{key}"' in source, key


# ---------------------------------------------------------------- 对话、人格和开关（真实会话存储）

UMO = "aiocqhttp:GroupMessage:1"


@pytest.fixture
def real(plugin, tmp_path, monkeypatch):
    """真实的对话管理器；会话设置存在内存字典里。"""
    from astrbot.core.conversation_mgr import ConversationManager
    from astrbot.core.db.sqlite import SQLiteDatabase
    from astrbot_plugin_chat_manager.core import llm_switch, persona, runner

    store = {}

    class Prefs:
        async def session_get(self, umo, key, default=None):
            return store.get((umo, key), default)

        async def session_put(self, umo, key, value):
            store[umo, key] = value

        async def session_remove(self, umo, key):
            store.pop((umo, key), None)

        async def get_async(self, scope, scope_id, key, default=None):
            return store.get((scope_id, key), default)

        async def put_async(self, scope, scope_id, key, value):
            store[scope_id, key] = value

        async def remove_async(self, scope, scope_id, key):
            store.pop((scope_id, key), None)

    import astrbot.core.conversation_mgr as mgr_module

    prefs = Prefs()
    monkeypatch.setattr(mgr_module, "sp", prefs)
    monkeypatch.setattr(runner, "sp", prefs)
    overrides = {}

    async def get_overrides(umo):
        return dict(overrides.get(umo, {}))

    async def update_overrides(umo, changes):
        current = overrides.setdefault(umo, {})
        for key, value in changes.items():
            current.pop(key, None) if value is None else current.__setitem__(key, value)

    for module in (llm_switch, persona):
        monkeypatch.setattr(module, "get_overrides", get_overrides)
        monkeypatch.setattr(module, "update_overrides", update_overrides)

    personas = [
        SimpleNamespace(persona_id="default", folder_id=None, prompt="p0"),
        SimpleNamespace(persona_id="猫 娘", folder_id="f1", prompt="喵"),
    ]
    profile = {
        "agent": {"runtime": "astrbot", "config": {"persona": {"persona_id": "default"}}},
        "provider_settings": {"enable": True},
    }
    context = plugin.context

    async def resolve(*, umo, platform_name):
        return overrides.get(umo, {}).get("agent.config.persona.persona_id", "default"), None, False

    async def folders():
        return [{"folder_id": "f1", "name": "角色", "children": []}]

    context.persona_manager = SimpleNamespace(
        personas=personas, resolve_selected_persona=resolve, get_folder_tree=folders,
        get_persona_v3_by_id=lambda pid: next(({"prompt": p.prompt} for p in personas if p.persona_id == pid), None))
    context.astrbot_config_mgr = SimpleNamespace(
        confs={"default": profile}, get_conf_info=lambda umo: {"id": "default"})
    db = SQLiteDatabase(str(tmp_path / "real.db"))
    context.conversation_manager = ConversationManager(db)
    return SimpleNamespace(plugin=plugin, context=context, db=db, store=store, overrides=overrides, mgr=context.conversation_manager)


async def ask(handler, *args, **kwargs):
    event = FakeEvent(group_id="1", platform="aiocqhttp", **kwargs)
    return (await collect(handler(event, *args)))[0][1], event


def test_conversation_commands(real):
    p = real.plugin

    async def go():
        await real.db.initialize()
        text, _ = await ask(p.list_cmd)
        assert "暂无对话" in text and "当前对话: 无" in text and "页" not in text
        assert "无历史记录" in (await ask(p.history_cmd))[0]
        assert "当前没有对话" in (await ask(p.delete_cmd))[0]
        assert "当前没有对话" in (await ask(p.rename_cmd, "x"))[0]

        for i in range(7):
            await real.mgr.new_conversation(UMO, title=f"标题{i}")
        first, _ = await ask(p.list_cmd)
        assert first.count("上次更新") == 6 and "第 1 页 | 共 2 页" in first and "/对话列表 2" in first
        assert "当前人格: default" in first and "会话隔离粒度: 群聊" in first
        last, _ = await ask(p.list_cmd, 99)
        assert last.count("上次更新") == 1 and "7. " in last and "第 2 页" in last

        items = await real.mgr.get_conversations(UMO)
        text, _ = await ask(p.switch_cmd, 7)
        assert items[6].title in text and await real.mgr.get_curr_conversation_id(UMO) == items[6].cid
        assert "用法" in (await ask(p.switch_cmd))[0]
        for bad in (0, -1, 8):
            assert "序号错误" in (await ask(p.switch_cmd, bad))[0]

        assert "用法" in (await ask(p.rename_cmd, " "))[0]
        assert "成功" in (await ask(p.rename_cmd, " 新 名字 "))[0]
        assert (await real.mgr.get_conversation(UMO, items[6].cid)).title == "新 名字"

        text, event = await ask(p.delete_cmd)
        assert "已删除" in text and event.extras["_clean_group_context_session"] is True
        assert len(await real.mgr.get_conversations(UMO)) == 6 and await real.mgr.get_curr_conversation_id(UMO) is None

        real.context.locale = "en-US"
        assert "Usage: /switch" in (await ask(p.switch_cmd))[0]

    run(go())


def test_state_follows_session_settings(real):
    p = real.plugin

    async def no_provider(umo=None):
        return None

    async def go():
        await real.db.initialize()
        real.context.get_db = lambda: real.db
        real.context.get_using_provider_async = no_provider
        text, _ = await ask(p.state_cmd)
        assert text == "📊 对话状态\n对话: 无\n人格: default\n大模型: 已开启\n会话隔离: 全群共用对话"
        await ask(p.persona_cmd, "猫 娘")
        await ask(p.llm_cmd, "")
        await real.mgr.new_conversation(UMO, title="计划")
        text, _ = await ask(p.state_cmd)
        assert "对话: 计划(" in text and "共 0 轮" in text and "人格: 猫 娘（本会话单独设置）" in text
        assert "大模型: 已关闭" in text and "还没有请求记录" in text and "累计用量" not in text
        assert "  人格: 猫 娘\n  上次更新" in (await ask(p.list_cmd))[0]
        private = FakeEvent(group_id="", platform="aiocqhttp")
        assert "会话隔离: 私聊" in (await collect(p.state_cmd(private)))[0][1]
        private = FakeEvent(group_id="", platform="aiocqhttp")
        assert "粒度: 私聊" in (await collect(p.list_cmd(private)))[0][1]
        real.context.config = {"agent": {"runtime": "dify", "config": {}}}
        text, _ = await ask(p.state_cmd)
        assert "第三方 Agent" in text and "对话: " not in text and "人格: " in text
        real.context.locale = "en-US"
        assert "Conversation status" in (await ask(p.state_cmd))[0]

    run(go())


def test_isolation_follows_actual_state(real):
    async def go():
        await real.db.initialize()
        event = FakeEvent(group_id="1", platform="aiocqhttp")
        event.set_extra("_session_isolated", True)
        assert "个人" in (await collect(real.plugin.list_cmd(event)))[0][1]
        event = FakeEvent(group_id="1", platform="aiocqhttp")
        event.set_extra("_session_isolated", False)
        real.context.config["platform_settings"]["unique_session"] = True
        assert "粒度: 群聊" in (await collect(real.plugin.list_cmd(event)))[0][1]

    run(go())


def test_history_shows_clean_text_newest_first(real):
    history = []
    for i in range(4):
        history += [
            {"role": "user", "content": [
                {"type": "text", "text": f"问{i}\n第二行"}, {"type": "text", "text": "<system_reminder>内部</system_reminder>"}]},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "t"}]},
            {"role": "tool", "content": "工具结果"},
            {"role": "assistant", "content": f"答{i}" + "长" * 200},
        ]

    async def go():
        await real.db.initialize()
        await real.mgr.new_conversation(UMO, content=history)
        first, _ = await ask(real.plugin.history_cmd)
        second, _ = await ask(real.plugin.history_cmd, 9)
        return first, second

    first, second = run(go())
    lines = first.splitlines()
    assert lines[1] == "👤: 问3 第二行" and lines[2].startswith("🤖: 答3") and lines[2].endswith("...")
    assert "共 2 页" in first and "问0" in second and "第 2 页" in second
    for hidden in ("system_reminder", "工具结果", "tool_calls", "[{"):
        assert hidden not in first + second


def test_third_party_runner(real, monkeypatch):
    from astrbot_plugin_chat_manager.core import runner

    p = real.plugin
    deleted, broken = [], {"t1"}

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["api_base"] == "http://df"

        async def delete_thread(self, thread_id):
            if thread_id in broken:
                raise RuntimeError("offline")
            deleted.append(thread_id)

        async def close(self):
            pass

    monkeypatch.setattr(runner, "DeerFlowAPIClient", Client)

    async def go():
        await real.db.initialize()
        real.context.config = {"agent": {"runtime": "dify", "config": {}}}
        real.store[UMO, "dify_conversation_id"] = "d"
        assert "不支持对话列表" in (await ask(p.list_cmd))[0]
        assert "重置对话成功" in (await ask(p.delete_cmd))[0] and (UMO, "dify_conversation_id") not in real.store

        # 线程删不掉时保留 ID，再次执行可以重试
        real.context.config = {"agent": {"runtime": "deerflow", "config": {"deerflow_api_base": "http://df"}}}
        real.store[UMO, runner.DEERFLOW_THREAD_ID_KEY] = "t1"
        assert "未完成" in (await ask(p.delete_cmd))[0]
        assert real.store[UMO, runner.DEERFLOW_PENDING_KEY] == ["t1"]
        broken.clear()
        assert "重置对话成功" in (await ask(p.delete_cmd))[0]
        assert deleted == ["t1"] and not real.store

    run(go())


def test_persona(real):
    p, key = real.plugin, "agent.config.persona.persona_id"

    async def say(args):
        return (await ask(p.persona_cmd, args))[0]

    async def go():
        text = await say("")
        assert "当前会话的人格: default\n默认人格: default" in text and "单独设置" not in text
        text = (await ask(p.persona_list_cmd))[0]
        assert "├ 📁 角色/\n│ ├ 👤 猫 娘\n\n👤 default" in text and "共 2 个" in text
        assert "喵" in (await ask(p.persona_view_cmd, " 猫 娘 "))[0]
        assert "不存在" in (await ask(p.persona_view_cmd, "无此人"))[0]
        assert "用法" in (await ask(p.persona_view_cmd, ""))[0]
        for word in ("无此人", "列表", "取消", "恢复默认"):
            assert "没有这个人格" in await say(word) and not real.overrides
        assert "切换成功" in await say(" 猫 娘 ") and real.overrides[UMO] == {key: "猫 娘"}
        text = await say("")
        assert "猫 娘（本会话单独设置）\n默认人格: default" in text
        assert "已取消" in (await ask(p.persona_unset_cmd))[0] and real.overrides[UMO] == {key: "[%None]"}
        assert "当前会话的人格: 无（" in await say("")
        assert "恢复默认" in await say("--inherit") and real.overrides[UMO] == {}
        real.context.config = {"agent": {"runtime": "dify", "config": {}}}
        await say("猫 娘")
        assert real.overrides[UMO] == {"agent.config.persona_id": "猫 娘"}
        await say("默认")
        assert real.overrides[UMO] == {}

    run(go())


@pytest.fixture
def builtin():
    """AstrBot 自带指令的真实登记信息，测完还原。"""
    import astrbot.builtin_stars.builtin_commands.main  # noqa: F401
    from astrbot.core.star.filter.command import CommandFilter
    from astrbot.core.star.star_handler import star_handlers_registry

    saved = []

    def change(name, command=None, alias=(), enabled=True):
        handler = star_handlers_registry.get_handler_by_full_name(f"astrbot.builtin_stars.builtin_commands.main_{name}")
        ref = next(item for item in handler.event_filters if isinstance(item, CommandFilter))
        saved.append((handler, ref, handler.enabled, ref.command_name, ref.alias))
        handler.enabled = enabled
        if command:
            ref.command_name, ref.alias = command, set(alias)

    yield change
    for handler, ref, enabled, command, alias in reversed(saved):
        handler.enabled, ref.command_name, ref.alias = enabled, command, alias


def test_replies_use_actual_builtin_names(real, builtin):
    """AstrBot 自带的指令在面板里改名或停用后，提示跟着变。"""
    p = real.plugin

    async def go():
        await real.db.initialize()

        async def switched():
            return (await ask(p.persona_cmd, "猫 娘"))[0]

        assert "发送 /reset 清空" in await switched()
        assert "/new 新建" in (await ask(p.switch_cmd))[0]
        builtin("reset", "清空", {"重置", "清空对话", "reset"})
        builtin("new_conv", "新对话", {"new"})
        assert "发送 /清空 或 /reset 清空" in await switched()
        for call in ((p.switch_cmd,), (p.rename_cmd, "x"), (p.delete_cmd,)):
            assert "/新对话 新建" in (await ask(*call))[0]
        await real.mgr.new_conversation(UMO)
        assert "/新对话 新建" in (await ask(p.delete_cmd))[0]
        real.context.locale = "en-US"
        assert "Use /清空 or /reset to clear" in await switched()
        real.context.locale = "zh-CN"
        builtin("reset", "清空", {"重置"})
        assert "发送 /清空 清空" in await switched()
        builtin("reset", enabled=False)
        assert await switched() == "人格切换成功。"

    run(go())


def test_replies_use_configured_prefix(real, builtin):
    """回复里提到的指令跟随 AstrBot 的指令前缀，不写死。"""
    import re

    p = real.plugin

    async def replies():
        calls = [
            (p.persona_cmd, "猫 娘"), (p.persona_cmd, "无此人"), (p.persona_cmd, ""), (p.persona_list_cmd,),
            (p.persona_view_cmd, ""), (p.llm_cmd, "乱写"), (p.switch_cmd,), (p.switch_cmd, 99),
            (p.rename_cmd, " "), (p.rename_cmd, "x"), (p.delete_cmd,),
        ]
        return [(await ask(*call))[0] for call in calls] + [
            (await collect(p.rewind_cmd(FakeEvent("回退 x"))))[0][1]]

    async def go():
        await real.db.initialize()
        for prefixes, shown in ((["#", "/"], "#"), ([], ""), (["", "!"], "!")):
            real.context.config["wake_prefix"] = prefixes
            for locale in ("zh-CN", "en-US"):
                real.context.locale = locale
                texts = await replies()
                assert not [t for t in texts if re.search(r"/[a-z一-龥]", t) or "{p" in t]
                assert f"{shown}reset" in texts[0] and f"{shown}new" in texts[6]

    run(go())


def test_llm_switch(real):
    key = "provider_settings.enable"

    async def say(mode=""):
        return (await ask(real.plugin.llm_cmd, mode))[0]

    async def go():
        assert "关闭" in await say() and real.overrides[UMO] == {key: False}
        assert "开启" in await say() and real.overrides[UMO] == {key: True}
        assert "恢复默认" in await say("默认") and real.overrides[UMO] == {}
        assert "用法" in await say("乱写") and real.overrides[UMO] == {}
        await asyncio.gather(say(), say())
        assert real.overrides[UMO] == {key: True}

    run(go())


def test_persona_in_missing_folder_is_listed(real):
    async def go():
        await real.db.initialize()
        real.context.persona_manager.personas.append(SimpleNamespace(persona_id="孤儿", folder_id="gone", prompt="x"))
        text, _ = await ask(real.plugin.persona_list_cmd)
        assert text.count("👤 孤儿") == 1 and text.count("👤 猫 娘") == 1 and "3" in text

    run(go())


@pytest.mark.parametrize("broken", ["{坏的", '{"a": 1}'])
def test_corrupted_history_is_reported(real, monkeypatch, broken):
    async def no_provider(umo=None):
        return None

    async def go():
        await real.db.initialize()
        real.context.get_db = lambda: real.db
        real.context.get_using_provider_async = no_provider
        cid = await real.mgr.new_conversation(UMO, title="坏对话")
        fetch = real.mgr.get_conversation

        async def corrupted(*args, **kwargs):
            conversation = await fetch(*args, **kwargs)
            conversation.history = broken
            return conversation

        monkeypatch.setattr(real.mgr, "get_conversation", corrupted)
        assert cid and "格式异常" in (await ask(real.plugin.history_cmd))[0]
        text, _ = await ask(real.plugin.state_cmd)
        assert "对话: 坏对话(" in text and "共 ? 轮" in text and "人格: default" in text

    run(go())
