"""测试环境：需要能导入 astrbot（用 AstrBot 的 venv 运行），插件目录名须为 astrbot_plugin_chat_manager。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
