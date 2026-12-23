"""对话管理：查看、切换、删除对话，回退和压缩上下文，切换人格，查看系统状态。

AstrBot 按处理函数所在模块绑定插件，所以带装饰器的函数都留在本文件，具体实现放在 core/ 下。
"""

from __future__ import annotations

import asyncio
from functools import partial
from pathlib import Path

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.provider import ProviderRequest
from astrbot.api.star import Context, Star, StarTools
from astrbot.core.star.filter.command import GreedyStr

from .core import compact, conversation, persona, rewind, status
from .core.common import PLUGIN_NAME, SKIP_SHIKI, TempFiles, command_rest, section
from .core.llm_switch import LLMSwitch

# 处理函数 -> 所属功能。功能关闭时把这些指令设为禁用，不再被匹配，也不会出现在指令列表里
HANDLER_FEATURES = {
    "rewind_cmd": "rewind", "cancel_rewind": "rewind",
    "context_cmd": "compact", "compact_cmd": "compact",
    "status_cmd": "status",
}
# 渲染服务打开页面的时限（毫秒），以及单次渲染请求的总时限（秒）
RENDER_PAGE_TIMEOUT_MS = 20000
RENDER_TIMEOUT = 90


class ChatManagerPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.data_dir = Path(StarTools.get_data_dir(PLUGIN_NAME))
        self.temp = TempFiles(self.data_dir / "tmp", max_age=3600)
        self.rewinder = rewind.Rewinder()
        self.prompts = compact.PromptCache()
        self.llm_switch = LLMSwitch()

    async def initialize(self):
        """只改内存里的指令启用状态，不写数据库；修改配置后插件重载时重新生效。"""
        from astrbot.core.star.star_handler import star_handlers_registry

        for handler in star_handlers_registry.get_handlers_by_module_name(type(self).__module__):
            feature = HANDLER_FEATURES.get(handler.handler_name)
            if feature and not self._on(feature):
                handler.enabled = False

    # ------------------------------------------------------------ 公共

    def _on(self, feature: str) -> bool:
        return bool(section(self.config, feature).get("enable", True))

    def _conversations(self):
        return self.context.conversation_manager

    @staticmethod
    def _text(event: AstrMessageEvent, text: str):
        """列表类回复固定发文字，不转成图片，方便复制。"""
        return event.plain_result(text).use_t2i(False)

    async def _render_html(self, tmpl: str, data: dict, *, options: dict, umo: str) -> str:
        """用 AstrBot 的渲染服务把 HTML 模板转成图片，返回插件临时目录里的图片路径。

        渲染服务的 Jinja2 不自动转义，所以在这里统一开启。
        """
        tmpl = f"{{% autoescape true %}}{tmpl}{SKIP_SHIKI}{{% endautoescape %}}"
        options = {"timeout": RENDER_PAGE_TIMEOUT_MS, **options}
        error = ""
        for _ in range(2):
            result = await asyncio.wait_for(
                self.html_render(tmpl, data, return_url=False, options=options, umo=umo), RENDER_TIMEOUT
            )
            # 服务端出错时，AstrBot 会把错误内容也存成图片文件，要看文件头才知道成没成功
            source = Path(result)
            content = await asyncio.to_thread(source.read_bytes)
            source.unlink(missing_ok=True)
            if content.startswith((b"\x89PNG", b"\xff\xd8")):
                return self.temp.write(content, ".png" if content.startswith(b"\x89PNG") else ".jpg")
            error = content[:200].decode("utf-8", errors="replace")
        raise RuntimeError(f"渲染服务没有返回图片: {error}")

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
        if self._on("compact"):
            self.prompts.remember(run_context)

    # ------------------------------------------------------------ 对话

    @filter.command("对话列表", alias={"ls"})
    async def list_cmd(self, event: AstrMessageEvent, page: int = 1):
        """查看对话列表：/对话列表 [页码]"""
        yield self._text(event, await conversation.conversation_list(self.context, event, page))

    @filter.command("切换对话", alias={"switch"})
    async def switch_cmd(self, event: AstrMessageEvent, index: int | None = None):
        """按对话列表里的序号切换对话：/切换对话 <序号>"""
        yield event.plain_result(await conversation.switch(self.context, event, index))

    @filter.command("重命名对话", alias={"rename"})
    async def rename_cmd(self, event: AstrMessageEvent, name: GreedyStr):
        """重命名当前对话：/重命名对话 <新名称>"""
        yield event.plain_result(await conversation.rename(self.context, event, name))

    @filter.permission_type(filter.PermissionType.SHARED_GROUP_ADMIN)
    @filter.command("删除对话", alias={"del"})
    async def delete_cmd(self, event: AstrMessageEvent):
        """删除当前对话；群聊没开会话隔离时仅管理员可用"""
        yield event.plain_result(await conversation.delete(self.context, event))

    @filter.command("历史记录", alias={"history"})
    async def history_cmd(self, event: AstrMessageEvent, page: int = 1):
        """查看当前对话的历史记录：/历史记录 [页码]"""
        yield self._text(event, await conversation.history(self.context, event, page))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("新建群对话", alias={"groupnew"})
    async def group_new_cmd(self, event: AstrMessageEvent, group_id: str = ""):
        """为指定的群新建并切换到新对话：/新建群对话 <群号>"""
        yield event.plain_result(await conversation.new_group_conversation(self.context, event, str(group_id)))

    # ------------------------------------------------------------ 对话回退

    @filter.command("回退")
    async def rewind_cmd(self, event: AstrMessageEvent):
        """回退最近几轮对话：/回退 [轮数]"""
        if not self._on("rewind"):
            return
        rounds = rewind.parse_rounds(command_rest(event))
        if rounds is None:
            text = rewind.USAGE
        else:
            text = await self.rewinder.rewind(self._conversations(), event.unified_msg_origin, rounds)
        yield event.plain_result(text)

    @filter.command("取消回退")
    async def cancel_rewind(self, event: AstrMessageEvent):
        """恢复刚才回退掉的对话"""
        if not self._on("rewind"):
            return
        yield event.plain_result(await self.rewinder.restore(self._conversations(), event.unified_msg_origin))

    # ------------------------------------------------------------ 上下文查看与压缩

    @filter.command("上下文", alias={"context"})
    async def context_cmd(self, event: AstrMessageEvent):
        """查看当前上下文有多长，包含人格、工具说明和历史"""
        if not self._on("compact"):
            return
        try:
            text = await compact.describe(self.context, self._conversations(), event.unified_msg_origin)
        except Exception as exc:
            logger.error(f"[上下文] 查看失败: {exc}", exc_info=True)
            text = "查看上下文失败，请稍后再试 ❌"
        yield event.plain_result(text)

    @filter.command("压缩", alias={"compact"})
    async def compact_cmd(self, event: AstrMessageEvent):
        """压缩当前对话的上下文：把较早的内容总结成摘要"""
        if not self._on("compact"):
            return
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

    # ------------------------------------------------------------ 人格与大模型

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("人格", alias={"persona"})
    async def persona_cmd(self, event: AstrMessageEvent, name: GreedyStr):
        """查看或切换当前会话的人格：/人格 [名称|默认]"""
        yield self._text(event, await persona.persona(self.context, event, name))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("人格列表", alias={"personas"})
    async def persona_list_cmd(self, event: AstrMessageEvent):
        """查看所有人格"""
        yield self._text(event, await persona.persona_list(self.context, event))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("查看人格", alias={"personaview"})
    async def persona_view_cmd(self, event: AstrMessageEvent, name: GreedyStr):
        """查看人格内容：/查看人格 <名称>"""
        yield self._text(event, await persona.view(self.context, event, name))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("取消人格", alias={"personaunset"})
    async def persona_unset_cmd(self, event: AstrMessageEvent):
        """当前会话不使用人格"""
        yield event.plain_result(await persona.unset(self.context, event))

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.command("大模型", alias={"llm"})
    async def llm_cmd(self, event: AstrMessageEvent, mode: GreedyStr):
        """开启或关闭当前会话的大模型聊天：/大模型 [默认]"""
        yield event.plain_result(await self.llm_switch.toggle(self.context, event.unified_msg_origin, mode))

    # ------------------------------------------------------------ 系统状态

    @filter.command("系统状态", alias={"status"})
    async def status_cmd(self, event: AstrMessageEvent):
        """查看系统运行状态图：CPU、内存、磁盘、网络、插件数量与运行时长"""
        if not self._on("status"):
            return
        stars = self.context.get_all_stars()
        try:
            path = await status.render_status_image(
                partial(self._render_html, umo=event.unified_msg_origin),
                section(self.config, "status"),
                platform_name=event.get_platform_name(),
                avatar_url=status.resolve_avatar_url(event),
                plugins=(len(stars), sum(1 for star in stars if star.activated)),
                data_dir=self.data_dir,
            )
        except Exception as exc:
            logger.error(f"[系统状态] 生成状态图片失败: {exc}")
            yield event.plain_result("生成状态图片失败，请检查配置或运行环境。")
            return
        yield event.image_result(path)
