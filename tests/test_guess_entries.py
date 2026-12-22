"""猜词入口的集成测试：设置及注册元数据使用当前 AstrBot。"""

import asyncio
import base64
import importlib
from types import SimpleNamespace

import pytest
from astrbot.core.message.message_event_result import MessageEventResult
from astrbot.core.platform.astr_message_event import AstrMessageEvent
from astrbot.core.platform.astrbot_message import AstrBotMessage, MessageMember
from astrbot.core.platform.message_type import MessageType
from astrbot.core.platform.platform_metadata import PlatformMetadata
from astrbot.core.star.star_handler import star_handlers_registry


def _handlers(name):
    return [
        h
        for h in star_handlers_registry
        if h.handler_name == name and h.handler_module_path.endswith(".main")
    ]


def _event(text="pple", *, current=None, wake=False, session="group:1", sender="player", bot="bot", group=True):
    obj = AstrBotMessage()
    obj.message_id = "1"
    obj.message = []
    obj.raw_message = {}
    obj.message_str = text
    obj.sender = MessageMember(sender, sender)
    obj.self_id = bot
    obj.session_id = session
    obj.type = MessageType.GROUP_MESSAGE if group else MessageType.FRIEND_MESSAGE
    if group:
        obj.group_id = "1"
    ev = AstrMessageEvent(text if current is None else current, obj, PlatformMetadata("test", "test", "test"), session)
    ev.is_at_or_wake_command = wake
    ev.is_wake = wake
    ev.trace = SimpleNamespace(record=lambda *a, **kw: None)
    return ev


class Cfg(dict):
    def save_config(self, **kwargs):
        self.update(kwargs.get("replace_config", {}))


def _images(result):
    return [
        c
        for c in result.chain
        if getattr(c, "file", "").startswith("base64://")
        and base64.b64decode(c.file.removeprefix("base64://")) == b"PNG"
    ]


@pytest.fixture
def runtime(wordle_env, monkeypatch):
    ds = wordle_env
    ds.get_dic_list = lambda: ["CET4"]
    ds.record_word = lambda *_: None
    main = importlib.import_module("v2.main")
    monkeypatch.setattr(main, "record_word", lambda *_: None)
    monkeypatch.setattr(main, "render_board_image", lambda *_: b"PNG")
    monkeypatch.setattr(main, "render_hint_image", lambda *_: b"PNG")
    inst = main.WordlePlugin(SimpleNamespace(), Cfg())
    yield main, inst
    asyncio.run(inst.terminate())


async def _collect(agen):
    out = []
    async for result in agen:
        out.append(result)
    return out


def test_guess_handler_is_registered_as_listener(runtime):
    main, inst = runtime
    assert _handlers("automatic_guess")


def test_register_listener_above_unrelated_handlers(runtime):
    """以框架的实际优先级机制确保联调顺序不被其他插件覆盖。"""
    main, inst = runtime
    h = _handlers("automatic_guess")[0]
    assert h.extras_configs.get("priority", 0) >= 1
