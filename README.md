# 对话管理

<img src="https://raw.githubusercontent.com/yiyinfaith/astrbot_plugin_chat_manager/main/logo.png" width="96" alt="对话管理">

在聊天里管理 AstrBot 的对话：查看、切换、删除和回退对话，查看对话状态，压缩上下文，切换人格，还能生成服务器状态图。

需要 AstrBot 4.30 或更高版本。

## 指令

指令要带唤醒前缀，默认是 `/`。

| 指令 | 英文别名 | 说明 | 权限 |
| --- | --- | --- | --- |
| `/对话列表 [页码]` | `/ls` | 列出当前会话的所有对话，每页 6 个 | 所有人 |
| `/对话状态` | `/context` | 查看当前对话的轮数、人格、大模型、上下文长度和累计用量 | 所有人 |
| `/切换对话 <序号>` | `/switch` | 切换到列表里对应序号的对话 | 所有人 |
| `/重命名对话 <新名称>` | `/rename` | 重命名当前对话 | 所有人 |
| `/删除对话` | `/del` | 删除当前对话；使用 Dify、Coze 等第三方运行器时为重置对话 | 私聊所有人；群聊没开会话隔离时仅管理员 |
| `/历史记录 [页码]` | `/history` | 查看当前对话的内容，最近的在前 | 所有人 |
| `/回退 [轮数]` | 无 | 删掉最近几轮对话，默认 1 轮，最多 10 轮 | 所有人 |
| `/取消回退` | 无 | 恢复刚才回退的内容，要在下一次对话前、30 分钟内使用 | 所有人 |
| `/压缩` | `/compact` | 把较早的对话总结成摘要，缩短上下文 | 所有人 |
| `/人格 [名称\|默认]` | `/persona` | 切换当前会话的人格，不带参数时查看当前人格 | 管理员 |
| `/人格列表` | `/personas` | 查看所有人格 | 管理员 |
| `/查看人格 <名称>` | `/personaview` | 查看人格内容 | 管理员 |
| `/取消人格` | `/personaunset` | 当前会话不使用人格 | 管理员 |
| `/大模型 [默认]` | `/llm` | 开启或关闭当前会话的大模型聊天 | 管理员 |
| `/系统状态` | `/status` | 生成系统状态图 | 所有人 |

指令的开关、权限和名称可以在 AstrBot 面板的指令管理里修改。新建对话、清空上下文用 AstrBot 自带的 `/new`、`/reset`。

### 恢复默认设置

`/人格` 和 `/大模型` 只影响当前会话。发送 `/人格 默认` 或 `/大模型 默认`，会去掉本会话的单独设置，重新跟随配置文件；`默认` 也可以写成 `--inherit`。

### 对话状态与压缩

- `/对话状态` 里的上下文长度，是最近一次请求时模型实际收到的输入，包含人格、工具说明、临时提示和历史。累计用量是这个对话所有请求的总和，和 AstrBot 的 `/stats` 一致。
- 上下文达到模型上限的约 82% 时，AstrBot 会按你的设置自动压缩或丢弃最早的对话，`/对话状态` 会显示还差多少。
- `/回退` 会换到一份新的对话，创建时间和累计用量随之重新计算；`/取消回退` 后恢复原样。
- `/压缩` 使用 AstrBot 的上下文压缩设置（压缩模型、提示词、保留比例），没选压缩模型时用当前对话模型。压缩后会多发一次很短的请求，实测新的上下文长度。
- AstrBot 的人格按会话保存，同一会话里的所有对话共用，所以 `/对话列表` 里每个对话显示的人格相同。
- 使用 Dify、Coze 等第三方运行器时，上下文不在 AstrBot 里，`/对话状态` 不显示对话和上下文，`/压缩` 不可用。

### 系统状态图

显示 CPU、内存、Swap、磁盘、网速、运行时间，以及已安装和已启用的插件数量。图片由 AstrBot 的文转图服务生成，本机不用装浏览器；图上的内容会发给该服务，可以在 AstrBot 的「文本转图像服务 API 地址」里换成自建服务。

## 配置

| 配置 | 默认值 | 说明 |
| --- | --- | --- |
| `status.is_use_default` | 开 | 从内置图库随机选背景图 |
| `status.background_images` | 空 | 自定义背景图链接，只支持公网图片，和内置图库一起随机 |
| `status.botNameColorful` | 关 | 标题使用彩虹渐变色 |
| `status.botNameColor` | `rgba(85,70,163,0.8)` | 标题颜色，关闭渐变时生效 |
| `status.botProfileblurs` | `0.8` | 头像透明度，0～1，越大越清晰 |
| `status.logoblurs` | `0.5` | 底部 Logo 透明度，0～1，越大越清晰 |
| `status.Backgroundblurs` | `15` | 背景模糊程度，0～100 |
| `status.Backgroundcolor` | `rgba(230, 215, 235, 0.692)` | 背景遮罩颜色 |
| `status.dashboardTextColor1`～`4` | 蓝、紫、绿、灰蓝 | CPU、内存、Swap、磁盘仪表盘的颜色 |
| `status.systeminformationTextColor` | `rgba(25,99,160,1)` | 系统信息文字颜色 |
| `status.DashedboxThickn` | `3` | 虚线框粗细，0～20 |
| `status.Dashedboxcolor` | `rgba(183,168,158,1)` | 虚线框颜色 |
| `status.title_font` | 空 | 标题和页脚字体，支持 ttf、otf、woff、woff2，不超过 15 MB |
| `status.body_font` | 空 | 仪表盘和系统信息字体，要求同上 |

颜色支持 `rgb()`、`rgba()` 和 `#` 开头的写法，写错时使用默认颜色。

## 交流与反馈

使用问题、Bug 反馈和功能建议欢迎加群交流：

<table>
  <thead>
    <tr><th>吟枢苑✨吟窝（插件反馈群）</th></tr>
  </thead>
  <tbody>
    <tr><td align="center">群号：1059351824</td></tr>
    <tr><td align="center"><img src="https://raw.githubusercontent.com/yiyinfaith/astrbot_plugin_chat_manager/main/assets/qq-group-chat.jpg" width="320" alt="吟枢苑插件反馈群二维码"></td></tr>
  </tbody>
</table>

## 参考与致谢

- 对话、人格和大模型指令移植自 AstrBot 官方的 [builtin_commands_extension](https://github.com/AstrBotDevs/builtin_commands_extension)。
- 对话回退参考 [llm_amnesia](https://github.com/SinkAbyss/astrbot_plugin_llm_amnesia)，系统状态图参考 [status-pro](https://github.com/tinkerbellqwq/astrbot_plugin_status-pro)。

感谢以上项目的作者。本插件以 [AGPL-3.0](LICENSE) 许可发布。
