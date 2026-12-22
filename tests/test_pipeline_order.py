"""以当前 AstrBot 的结果处理与递归分发顺序验证自动猜词反馈确实能交付。"""

import asyncio
import importlib
import time
from types import SimpleNamespace

from astrbot.core.pipeline.stage import Stage
from astrbot.core.pipeline.context_utils import call_handler
from astrbot.core.pipeline.scheduler import PipelineScheduler

from test_guess_entries import Cfg, _collect, _event


def test_listener_result_reaches_respond_and_suppresses_default_llm(wordle_env, monkeypatch):
    ds = wordle_env
    main = importlib.import_module("v2.main")
    monkeypatch.setattr(main, "record_word", lambda *_: None)
    monkeypatch.setattr(main, "render_board_image", lambda *_: b"PNG")
    inst = main.WordlePlugin(SimpleNamespace(), Cfg())
    game = main.Wordle("test", "测试", is_valid=lambda _: True)
    inst._games["group:1"] = main.GameSession(game=game, start_ts=time.time(), umo="group:1")
    delivered = []
    llm_calls = []
    event = _event("hint")
    event.should_call_llm(False)

    class DispatchStage(Stage):
        async def initialize(self, ctx):
            pass

        async def process(self, event):
            async for _ in call_handler(event, inst.automatic_guess):
                yield
            # 与 AstrBot ProcessStage 的默认模型请求判定等价：未禁止、结果未停止才继续。
            if (
                not event._has_send_oper
                and event.is_at_or_wake_command
                and not event.call_llm
                and ((event.get_result() and not event.is_stopped()) or not event.get_result())
            ):
                llm_calls.append(event)
                yield

    class RespondStage(Stage):
        async def initialize(self, ctx):
            pass

        async def process(self, event):
            result = event.get_result()
            if result is not None and result.chain:
                delivered.append(event._outline_chain(result.chain))
            yield

    async def go():
        # 直接使用真实调度器的洋葱式递归，避免替身颠倒结果交付与停止判定。
        scheduler = PipelineScheduler.__new__(PipelineScheduler)
        scheduler.stages = [DispatchStage(), RespondStage()]
        event.is_at_or_wake_command = True
        await scheduler._process_stages(event)
        assert len(delivered) == 1, "自动猜词反馈必须交付，不能因提前停止而被丢弃"
        assert llm_calls == [], "自动猜词成功后不能再触发默认 LLM 回复"
        assert game.guessed_words == ["hint"]
        assert event.is_stopped(), "完成反馈后应阻止其它低优先级处理器重复处理"
        await inst.terminate()

    asyncio.run(go())
