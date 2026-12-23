"""回退和系统状态图的纯逻辑测试，不需要网络。"""

import asyncio
import json
from pathlib import Path

import pytest

from astrbot_plugin_chat_manager.core import rewind, status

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
    assert asyncio.run(rewinder.rewind(mgr, "qq:Private:1", 1)) == CONFLICT_MESSAGE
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


def status_html(metrics, cfg, **kwargs):
    return render_like_service(status.TEMPLATE_PATH.read_text(encoding="utf-8"), status.build_context(metrics, cfg, **kwargs))


def test_status_color_validation_and_helpers():
    assert status.safe_css_color("rgba(29,131,190,1)", "#000") == "rgba(29,131,190,1)"
    assert status.safe_css_color("#abc", "#000") == "#abc"
    # 拦截 CSS 注入与非法值
    assert status.safe_css_color("red; background:url(http://127.0.0.1)", "rgba(1,2,3,1)") == "rgba(1,2,3,1)"
    assert status.rgba_to_hex("rgba(29,131,190,1)") == "#1d83be"
    assert status.rgba_to_hex("rgba(999,0,0,1)", "#123456") == "#123456"
    assert status.format_bytes_rate(512) == "512 B/s"
    assert status.format_bytes_rate(2048) == "2.0 KB/s"
    assert status.format_bytes_rate(3 * 1024 * 1024) == "3.0 MB/s"
    assert status.format_uptime(90061) == "It has been running  1 days 1 hours 1 minutes"


def test_status_html_escaping_fonts_and_background():
    # 只选公网背景，拦截内网/file 路径
    bg = status.pick_background_url(
        {"is_use_default": False, "background_images": ["http://127.0.0.1/a.jpg", "https://example.com/bg.jpg"]}
    )
    assert bg == "https://example.com/bg.jpg"
    assert status.pick_background_url({"is_use_default": True, "background_images": []}).startswith("https://")

    metrics = asyncio.run(status.collect_metrics((12, 9), sample_seconds=0.05))
    assert len(metrics["dashboard"]) == 4 and metrics["plugins_text"] == "Loaded 12 plugins, 9 enabled"
    html_text = status_html(
        metrics,
        {"botNameColorful": True, "Backgroundcolor": "rgba(230,215,235,0.7)", "DashedboxThickn": 4},
        platform_name="<script>alert(1)</script>",
        avatar_url="http://127.0.0.1/secret.png",
        background_image="https://example.com/bg.jpg",
    )
    assert "<script>alert(1)</script>" not in html_text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text
    assert "http://127.0.0.1/secret.png" not in html_text
    assert "@font-face" not in html_text
    assert "linear-gradient(to right" in html_text


def _real_font():
    import matplotlib

    return Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"


def test_status_custom_uploaded_fonts(tmp_path, monkeypatch, caplog):
    pytest.importorskip("astrbot")
    import base64
    import io

    from fontTools.ttLib import TTFont

    font_dir = tmp_path / "files" / "status_title_font"
    font_dir.mkdir(parents=True)
    (font_dir / "title.ttf").write_bytes(_real_font().read_bytes())
    (font_dir / "body.woff2").write_bytes(b"fake-woff2-bytes")
    (font_dir / "bad.txt").write_text("not a font", encoding="utf-8")
    cfg = {"title_font": ["files/status_title_font/title.ttf"], "body_font": ["files/status_title_font/body.woff2"]}
    metrics = asyncio.run(status.collect_metrics((2, 1), sample_seconds=0.05))
    kwargs = dict(platform_name="aiocqhttp", avatar_url="https://example.com/a.png", background_image="", data_dir=tmp_path)

    # 能读的字体裁剪后内嵌，只剩图上用到的字；读不了但不大的原样内嵌
    data = status.build_context(metrics, cfg, **kwargs)
    raw = base64.b64decode(data["title_font"]["data_uri"].split(",", 1)[1])
    assert len(raw) < _real_font().stat().st_size / 5
    cmap = TTFont(io.BytesIO(raw)).getBestCmap()
    assert ord("A") in cmap and ord("Ж") not in cmap
    html_text = status_html(metrics, cfg, **kwargs)
    assert 'src: url("data:font/ttf;base64,' in html_text and 'format("truetype")' in html_text
    assert 'src: url("data:font/woff2;base64,' in html_text and 'format("woff2")' in html_text
    assert 'font-family: "StatusTitle";' in html_text and 'font-family: "StatusBody";' in html_text

    # 裁剪不了又太大的字体不内嵌，改用系统字体
    (font_dir / "body.woff2").write_bytes(b"x" * (status.MAX_INLINE_FONT_BYTES + 1))
    data = status.build_context(metrics, cfg, **kwargs)
    assert data["title_font"] and data["body_font"] is None

    # 拒绝路径穿越与非字体后缀
    assert status.resolve_uploaded_font(["files/status_title_font/title.ttf"], tmp_path)["path"] == str(font_dir / "title.ttf")
    assert status.resolve_uploaded_font(["../outside.ttf"], tmp_path) is None
    assert status.resolve_uploaded_font(["/etc/passwd"], tmp_path) is None
    assert status.resolve_uploaded_font(["files/status_title_font/bad.txt"], tmp_path) is None
    assert status.resolve_uploaded_font([], tmp_path) is None


def test_status_retries_without_font_when_render_fails(tmp_path, monkeypatch):
    (tmp_path / "t.ttf").write_bytes(_real_font().read_bytes())

    async def no_image(url, **kwargs):
        return ""

    monkeypatch.setattr(status, "inline_image", no_image)
    calls = []

    async def render(tmpl, data, *, options):
        assert tmpl == status.TEMPLATE_PATH.read_text(encoding="utf-8")
        assert options["viewport_width"] == 1000 and options["full_page"] is True
        calls.append(bool(data["title_font"]))
        if data["title_font"]:
            raise RuntimeError("413")
        return "out.png"

    def go(cfg):
        return asyncio.run(status.render_status_image(
            render, cfg, platform_name="x", avatar_url="", plugins=(1, 1), data_dir=tmp_path))

    assert go({"title_font": ["t.ttf"]}) == "out.png" and calls == [True, False]

    async def broken(*args, **kwargs):
        raise RuntimeError("down")

    with pytest.raises(RuntimeError):
        asyncio.run(status.render_status_image(broken, {}, platform_name="x", avatar_url="", plugins=(1, 1)))


def test_audit_status_presigned_url_and_nan_clamp():
    pytest.importorskip("astrbot")
    metrics = asyncio.run(status.collect_metrics((5, 1), sample_seconds=0.05))
    html_text = status_html(
        metrics,
        {"botProfileblurs": float("nan"), "Backgroundblurs": float("inf")},
        platform_name="aiocqhttp",
        avatar_url="https://example.com/a.png",
        background_image="https://oss.example.com/bg.jpg?Expires=123&Signature=abc",
    )
    assert '<img class="__bg-image" src="https://oss.example.com/bg.jpg?Expires=123&amp;Signature=abc"' in html_text
    assert "opacity: 0.8;" in html_text
    assert "blur(15px)" in html_text


def test_status_disk_falls_back_to_root(monkeypatch):
    import psutil

    monkeypatch.setattr(psutil, "disk_partitions", lambda all=False: [])
    metrics = asyncio.run(status.collect_metrics((1, 1), sample_seconds=0.05))
    assert "0.0/0.0" not in str(metrics) and any(d["label"] == "DISK" and d["progress"] > 0 for d in metrics["dashboard"])
