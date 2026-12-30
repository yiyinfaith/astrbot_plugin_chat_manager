"""对话管理：查看、切换、删除对话，回退和压缩上下文，切换人格。

AstrBot 按处理函数所在模块绑定插件，所以带装饰器的函数都留在本文件，具体实现放在 core/ 下。
"""

from __future__ import annotations

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from astrbot.api.star import Context, Star
from astrbot.core.star.filter.command import GreedyStr

from .core import compact, conversation, persona, rewind, state
from .core.common import command_prefix, command_rest
from .core.llm_switch import LLMSwitch


class ChatManagerPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        self.rewinder = rewind.Rewinder()
        self.prompts = compact.PromptCache()
        self.llm_switch = LLMSwitch()

    # ------------------------------------------------------------ 公共

    def _conversations(self):
        return self.context.conversation_manager

    @staticmethod
    def _text(event: AstrMessageEvent, text: str):
        """列表类回复固定发文字，不转成图片，方便复制。"""
        return event.plain_result(text).use_t2i(False)

    # ------------------------------------------------------------ 钩子

    @filter.on_llm_request()
    async def on_llm_request(self, event: AstrMessageEvent, req: ProviderRequest):
        """会话里开始新的对话后，之前回退的内容不能再恢复，并顺手清理废弃的旧分支。"""
        try:
            await self.rewinder.drop_and_cleanup(self._conversations(), event.unified_msg_origin)
        except Exception:
            self.rewinder.drop(event.unified_msg_origin)

    @filter.on_agent_done(priority=1000)
    async def on_agent_done(self, event: AstrMessageEvent, run_context, response):
        """记住这一轮的人格和工具，压缩后实测上下文时要用。"""
        self.prompts.remember(run_context)

    # ------------------------------------------------------------ 对话

    @filter.command("对话列表", alias={"ls"})
    async def list_cmd(self, event: AstrMessageEvent, page: int = 1):
        """[页码]，查看对话列表；不填时看第 1 页"""
        yield self._text(event, await conversation.conversation_list(self.context, event, page))

    @filter.command("对话状态", alias={"context"})
    async def state_cmd(self, event: AstrMessageEvent):
        """查看当前对话的状态：轮数、人格、大模型、上下文长度和累计用量"""
        try:
            text = await state.describe(self.context, self._conversations(), event)
        except Exception as exc:
            logger.error(f"[对话状态] 查看失败: {exc}", exc_info=True)
            text = "查看对话状态失败，请稍后再试 ❌"
        yield self._text(event, text)

    @filter.command("切换对话", alias={"switch"})
    async def switch_cmd(self, event: AstrMessageEvent, index: int | None = None):
        """<序号>，切换到对话列表里的这个对话"""
        yield event.plain_result(await conversation.switch(self.context, event, index))

    @filter.command("重命名对话", alias={"rename"})
    async def rename_cmd(self, event: AstrMessageEvent, name: GreedyStr):
        """<新名称>，给当前对话改名"""
        yield event.plain_result(await conversation.rename(self.context, event, name))

    @filter.permission_type(filter.PermissionType.SHARED_GROUP_ADMIN)
    @filter.command("删除对话", alias={"del"})
    async def delete_cmd(self, event: AstrMessageEvent):
        """删除当前对话"""
        yield event.plain_result(await conversation.delete(self.context, event))

    @filter.command("历史对话", alias={"history"})
    async def history_cmd(self, event: AstrMessageEvent, page: int = 1):
        """[页码]，查看当前对话的聊天记录；不填时看第 1 页"""
        yield self._text(event, await conversation.history(self.context, event, page))

    # ------------------------------------------------------------ 对话回退

    @filter.command("回退")
    async def rewind_cmd(self, event: AstrMessageEvent):
        """[轮数]，删掉最近几轮对话，最多 10 轮；不填时删 1 轮"""
        prefix = command_prefix(self.context, event.unified_msg_origin)
        rounds = rewind.parse_rounds(command_rest(event))
        if rounds is None:
            text = rewind.USAGE.format(p=prefix)
        else:
            text = await self.rewinder.rewind(self._conversations(), event.unified_msg_origin, rounds, prefix)
        yield event.plain_result(text)

    @filter.command("取消回退")
    async def cancel_rewind(self, event: AstrMessageEvent):
        """恢复刚才回退掉的对话"""
        yield event.plain_result(await self.rewinder.restore(self._conversations(), event.unified_msg_origin))

    # ------------------------------------------------------------ 上下文压缩

    @filter.command("压缩", alias={"compact"})
    async def compact_cmd(self, event: AstrMessageEvent):
        """压缩当前对话的上下文：把较早的内容总结成摘要"""
        umo = event.unified_msg_origin
        try:
            done, text = await compact.compact(self.context, self._conversations(), umo, self.prompts)
            if done:
                # 历史已经改写，之前回退的内容不能再恢复
                await self.rewinder.drop_and_cleanup(self._conversations(), umo)
        except Exception as exc:
            logger.error(f"[上下文压缩] 压缩失败: {exc}", exc_info=True)
            text = "压缩失败，请稍后再试 ❌"
        yield event.plain_result(text)

    # ------------------------------------------------------------ 人格与模型开关

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("人格", alias={"persona"})
    async def persona_cmd(self, event: AstrMessageEvent, name: GreedyStr):
        """[名称|默认]，切换当前会话的人格，「默认」跟随配置文件；不填时查看当前人格"""
        yield self._text(event, await persona.persona(self.context, event, name))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("人格列表", alias={"personas"})
    async def persona_list_cmd(self, event: AstrMessageEvent):
        """查看所有人格"""
        yield self._text(event, await persona.persona_list(self.context, event))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("查看人格", alias={"personaview"})
    async def persona_view_cmd(self, event: AstrMessageEvent, name: GreedyStr):
        """<名称>，查看这个人格的内容"""
        yield self._text(event, await persona.view(self.context, event, name))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("取消人格", alias={"personaunset"})
    async def persona_unset_cmd(self, event: AstrMessageEvent):
        """当前会话不使用人格"""
        yield event.plain_result(await persona.unset(self.context, event))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("模型开关", alias={"llm"})
    async def llm_cmd(self, event: AstrMessageEvent, mode: GreedyStr):
        """[默认]，跟随配置文件的设置；不填时开启或关闭当前会话的大模型聊天"""
        yield event.plain_result(await self.llm_switch.toggle(self.context, event.unified_msg_origin, mode))
