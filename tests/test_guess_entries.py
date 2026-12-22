"""猜词入口的集成测试：设置及注册元数据使用当前 AstrBot。"""

import asyncio
import base64
import importlib
import time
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
    ds.get_dic_list = lambda: ["school"]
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


def _open(main, inst, game=None, **kw):
    game = game or main.Wordle("apple", "苹果", is_valid=lambda _: True)
    info = main.GameSession(game=game, start_ts=time.time(), umo="group:1", **kw)
    inst._games["group:1"] = info
    return info


def test_listener_accepts_bare_hint_as_word(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("test", "测试", is_valid=lambda _: True)
        info = _open(main, inst, game)
        ev = _event("hint")
        out = await _collect(inst.automatic_guess(ev))
        assert len(out) == 1
        assert _images(out[0])
        assert game.guessed_words == ["hint"]
        assert info.start_ts > 0
        assert ev.is_stopped()
        assert ev.call_llm is True
        inst._stop_game("group:1")

    asyncio.run(go())


def test_listener_normalizes_uppercase_word(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("test", "测试", is_valid=lambda _: True)
        _open(main, inst, game)
        ev = _event("  HINT  ", current="HINT")
        out = await _collect(inst.automatic_guess(ev))
        assert len(out) == 1
        assert game.guessed_words == ["hint"]
        inst._stop_game("group:1")

    asyncio.run(go())


def test_listener_ignores_bare_word_when_length_differs(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("apple", "苹果", is_valid=lambda _: True)
        info = _open(main, inst, game)
        ev = _event("hint")
        assert await _collect(inst.automatic_guess(ev)) == []
        assert game.guessed_words == []
        assert not ev.is_stopped()
        assert info.start_ts > 0
        inst._stop_game("group:1")

    asyncio.run(go())


def test_listener_ignores_slash_commands_and_chat(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("apple", "苹果", is_valid=lambda _: True)
        _open(main, inst, game)
        for raw, current in [("/hint", "hint"), ("/guess apple", "guess apple"), ("hello apple", "hello apple"), ("hint!", "hint!"), ("foo/hint", "foo/hint")]:
            ev = _event(raw, current=current, wake=True)
            assert await _collect(inst.automatic_guess(ev)) == []
            assert game.guessed_words == []
        inst._stop_game("group:1")

    asyncio.run(go())


def test_listener_is_silent_without_session_game(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        ev = _event("hint")
        assert await _collect(inst.automatic_guess(ev)) == []
        assert not ev.is_stopped()

    asyncio.run(go())


def test_listener_isolated_by_session(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("apple", "苹果", is_valid=lambda _: True)
        _open(main, inst, game)
        ev = _event("hint", session="group:2")
        assert await _collect(inst.automatic_guess(ev)) == []
        assert game.guessed_words == []
        inst._stop_game("group:1")

    asyncio.run(go())


def test_listener_ignores_bot_echo(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("apple", "苹果", is_valid=lambda _: True)
        _open(main, inst, game)
        ev = _event("hint", sender="bot", bot="bot")
        assert await _collect(inst.automatic_guess(ev)) == []
        assert game.guessed_words == []
        inst._stop_game("group:1")

    asyncio.run(go())


def test_listener_rejects_duplicate_without_restarting_timer(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("test", "测试", is_valid=lambda _: True)
        game.guessed_words.append("hint")
        before = time.time() - 10
        info = main.GameSession(game=game, start_ts=before, umo="group:1")
        inst._games["group:1"] = info
        ev = _event("hint")
        out = await _collect(inst.automatic_guess(ev))
        assert [r.get_plain_text() for r in out] == ["该词已被同伴或你自己测试过了，换个方向吧～"]
        assert info.start_ts == before
        assert ev.is_stopped()
        inst._stop_game("group:1")

    asyncio.run(go())


def test_listener_rejects_illegal_without_restarting_timer(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("test", "测试", is_valid=lambda _: False)
        before = time.time() - 10
        info = main.GameSession(game=game, start_ts=before, umo="group:1")
        inst._games["group:1"] = info
        ev = _event("hint")
        out = await _collect(inst.automatic_guess(ev))
        assert [r.get_plain_text() for r in out] == ["「hint」不是合法的英文单词，请换个词。"]
        assert info.start_ts == before
        assert ev.is_stopped()
        inst._stop_game("group:1")

    asyncio.run(go())


def test_listener_win_ends_game_with_one_reply(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("apple", "苹果", is_valid=lambda _: True)
        _open(main, inst, game)
        ev = _event("APPLE", current="APPLE")
        out = await _collect(inst.automatic_guess(ev))
        assert len(out) == 1
        assert _images(out[0])
        assert "苹果" in out[0].get_plain_text()
        assert ev.is_stopped()
        assert "group:1" not in inst._games

    asyncio.run(go())


def test_listener_loss_ends_game_with_one_reply(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("apple", "苹果", is_valid=lambda _: True)
        game.guessed_words = ["grape", "peach", "mango", "lemon", "melon"]
        _open(main, inst, game)
        ev = _event("berry")
        out = await _collect(inst.automatic_guess(ev))
        assert len(out) == 1
        assert "很遗憾" in out[0].get_plain_text()
        assert "group:1" not in inst._games
        assert ev.is_stopped()

    asyncio.run(go())


def test_listener_does_not_start_timer_for_daily(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("apple", "苹果", is_valid=lambda _: True)
        date_key = main._get_daily_date_key(inst._daily_reset_hour)
        info = _open(main, inst, game, is_daily=True, date_key=date_key)
        ev = _event("grape")
        out = await _collect(inst.automatic_guess(ev))
        assert len(out) == 1
        assert info.timer_task is None
        assert game.guessed_words == ["grape"]
        ev2 = _event("apple")
        out = await _collect(inst.automatic_guess(ev2))
        assert len(out) == 1
        assert "group:1" not in inst._games
        assert inst._daily_used[(ev2.get_sender_id(), date_key)] == "apple"

    asyncio.run(go())


def test_listener_works_for_absurdle(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Absurdle(["apple", "apply", "ample"], 5, is_valid=lambda _: True)
        _open(main, inst, game)
        ev = _event("ample")
        out = await _collect(inst.automatic_guess(ev))
        assert len(out) == 1
        assert _images(out[0])
        assert game.guessed_words == ["ample"]
        assert ev.is_stopped()
        inst._stop_game("group:1")

    asyncio.run(go())


def test_bare_command_words_do_not_trigger_commands(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        # 私聊时 AstrBot 将原文去掉 / 的 hint 标记为可执行命令，插件必须再判断原文。
        game = main.Wordle("apple", "苹果", is_valid=lambda _: False)
        _open(main, inst, game)
        ev = _event("hint", current="hint", wake=True)
        assert await _collect(inst.cmd_hint(ev)) == []
        ev2 = _event("guess", current="guess", wake=True)
        assert await _collect(inst.cmd_guess(ev2)) == []
        ev3 = _event("wordle", current="wordle", wake=True)
        assert await _collect(inst.cmd_wordle(ev3)) == []
        assert inst._games["group:1"].game is game
        inst._stop_game("group:1")

    asyncio.run(go())


def test_slash_commands_remain_available(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = main.Wordle("apple", "苹果", is_valid=lambda _: True)
        _open(main, inst, game)
        ev = _event("/hint", current="hint", wake=True)
        out = await _collect(inst.cmd_hint(ev))
        assert len(out) == 1
        assert game.guessed_words == []
        # 斜杠并不改变猜词命令的功能。
        ev2 = _event("/guess grape", current="guess grape", wake=True)
        out = await _collect(inst.cmd_guess(ev2))
        assert len(out) == 1
        assert game.guessed_words == ["grape"]
        inst._stop_game("group:1")

    asyncio.run(go())
