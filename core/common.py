"""各功能共用的小工具：配置读取、参数解析、临时文件。"""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

PLUGIN_NAME = "astrbot_plugin_chat_manager"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
)
# AstrBot 会给每个模板塞进 2 MB 多的代码高亮脚本，让出图多花几秒；模板里已有这个标记时它就不再添加
SKIP_SHIKI = "{# astrbot-t2i-shiki-runtime #}"


def section(config: Any, name: str) -> dict:
    """读取配置里的分组（object），缺失时返回空字典。"""
    value = config.get(name) if config is not None else None
    return value if isinstance(value, dict) else {}


def command_rest(event: Any) -> str:
    """去掉指令名后的参数文本，例如 `回退 2` -> `2`。"""
    parts = (getattr(event, "message_str", "") or "").strip().split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


class TempFiles:
    """插件数据目录下的临时文件，按存活时间清理。"""

    def __init__(self, root: Path, max_age: float = 3600):
        self.root = Path(root)
        self.max_age = max_age
        self.root.mkdir(parents=True, exist_ok=True)

    def new_path(self, suffix: str = ".png", prefix: str = "status") -> str:
        self.cleanup()
        return str(self.root / f"{prefix}_{uuid.uuid4().hex[:12]}{suffix}")

    def write(self, data: bytes, suffix: str = ".png", prefix: str = "status") -> str:
        path = self.new_path(suffix, prefix)
        Path(path).write_bytes(data)
        return path

    def cleanup(self) -> None:
        now = time.time()
        for item in self.root.glob("*"):
            try:
                if item.is_file() and now - item.stat().st_mtime > self.max_age:
                    item.unlink()
            except OSError:
                pass
