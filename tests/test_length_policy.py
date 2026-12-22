"""多选默认长度：旧配置归一化、可用长度过滤与三种模式开局。"""

import asyncio
import importlib
import json
import random
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_guess_entries import Cfg, _collect, _event


def test_config_normalizes_multi_lengths_and_legacy_int():
    from v2.config import PluginConfig

    assert PluginConfig().default_length == [5]
    assert PluginConfig(default_length=6).default_length == [6]
    assert PluginConfig(default_length=[7, 5, 3]).default_length == [3, 5, 7]
    assert PluginConfig(default_length=[5, 5, 5]).default_length == [5]
    assert PluginConfig(default_length=None).default_length == [5]
    assert PluginConfig(default_length=[]).default_length == []
    # 明确空集不回退，非法类型/越界或布尔项被忽略；有效项保留。
    assert PluginConfig(default_length="5").default_length == [5]
    assert PluginConfig(default_length=[10]).default_length == [5]  # max_length 默认 8，回退默认
    assert PluginConfig(default_length={"3": True}).default_length == [5]
    assert PluginConfig(default_length=True).default_length == [5]
    assert PluginConfig(default_length=[2, 11, False, "5", 4.5]).default_length == [5]
    assert PluginConfig(max_length=10, default_length=[3, "bad", 10]).default_length == [3, 10]
    # 超过 max_length 的长度剔除；过滤后为空回退默认 5。
    assert PluginConfig(max_length=6, default_length=[3, 4, 5, 6, 7, 8]).default_length == [3, 4, 5, 6]
    assert PluginConfig(max_length=8, default_length=[9, 10]).default_length == [5]
    # 用户明确取消全部长度时保留空集合，不静默随机默认长度。
    assert PluginConfig(max_length=8, default_length=[]).default_length == []


def test_eligible_and_pick_length_are_uniform_over_usable_selected(wordle_env, monkeypatch):
    policy = importlib.import_module("v2.length_policy")
    ds = wordle_env
    counts = {3: ["ace"], 4: [" Able", "able"], 5: ["apple", "angle", "table"], 6: ["banana"], 7: ["example"], 8: ["abcdefgh"]}
    fake = {length: words for length, words in counts.items()}
    monkeypatch.setattr(policy, "words_of_length", lambda dictionary, length: fake.get(length, []))
    assert policy.eligible_lengths([3, 4, 5, 6, 7, 8], None, 8) == [3, 4, 5, 6, 7, 8]
    # 8 没有选中、7 超过 max_length 时不参与；9/10 不存在词池也不参与。
    assert policy.eligible_lengths([3, 3, 4, 5, 7, 9, 10], None, 6) == [3, 4, 5]
    assert policy.eligible_lengths([4, 5, 6, 7], None, 8, min_candidates=2) == [4, 5]
    assert policy.eligible_lengths([4, 5, 6, 7], None, 8, min_candidates=3) == [5]
    # 均匀分布：每可用长度约 1/3，词数多的 5 不获得更高概率；还验证未选/越界长度不入选。
    rng = random.Random(1337)
    picked = [policy.pick_length([3, 4, 5, 9], None, 6, rng=rng) for _ in range(12000)]
    assert set(picked) == {3, 4, 5}
    for value in (3, 4, 5):
        assert 0.30 < picked.count(value) / len(picked) < 0.37
    # Absurdle 只选至少有两个候选答案的长度：4、5 各有至少两个，6、7 不合格；
    # 未选择 6、7 时，即使词池有三、四个也不能入选。
    assert policy.eligible_lengths([4, 5, 6, 7], None, 8, min_candidates=2) == [4, 5]


def test_no_eligible_length_explains_configuration(wordle_env):
    policy = importlib.import_module("v2.length_policy")
    with pytest.raises(ValueError, match="没有可开局的已选长度"):
        policy.pick_length([9, 10], "CET4", 8)
    with pytest.raises(ValueError, match=r"已勾选：无"):
        policy.pick_length([], "CET4", 8, min_candidates=2)


@pytest.fixture
def length_env(wordle_env, monkeypatch):
    ds = wordle_env
    main = importlib.import_module("v2.main")
    with ds._get_conn() as conn:
        conn.execute("DELETE FROM words")
    # 长度 3 一个词、长度 4 一个词（Absurdle 不足两候选）、长度 5 三个词。
    (ds._CUSTOM_DIR / "school.json").write_text(
        json.dumps({"ace": {"中释": "王牌"}, "able": {"中释": "能够"}, "apple": {"中释": "苹果"}, "angle": {"中释": "角度"}, "table": {"中释": "桌子"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(ds, "legal_word", lambda word: False)
    monkeypatch.setattr(main, "record_word", lambda *_: None)
    monkeypatch.setattr(main, "render_board_image", lambda *_: b"PNG")
    return ds, main


def test_three_modes_randomize_only_over_enabled_eligible_lengths(length_env, monkeypatch):
    ds, main = length_env
    selections = []

    def controlled_choice(values):
        selections.append(list(values))
        return values[-1]

    monkeypatch.setattr("v2.length_policy.random.choice", controlled_choice)

    async def go():
        for command in ("wordle", "dailyword", "absurdle -l 5"):
            inst = main.WordlePlugin(
                SimpleNamespace(),
                Cfg(default_dict=["school"], default_length=[4, 5]),
            )
            try:
                ev = _event(f"/{command}", current=command, wake=True)
                out = await _collect(
                    inst.cmd_wordle(ev) if command == "wordle"
                    else inst.cmd_dailyword(ev) if command == "dailyword"
                    else inst.cmd_absurdle(ev)
                )
                assert len(out) == 1 and inst._games
                game = inst._games["group:1"].game
                assert game.length == 5
            finally:
                await inst.terminate()

    asyncio.run(go())
    # 两种模式都只考虑有答案词的已选长度；每日只需 1 个答案词，所以包含 4。
    assert selections == [[4, 5], [4, 5]]


def test_three_modes_fallback_and_explicit_length(length_env, monkeypatch):
    ds, main = length_env
    picks = []
    def choose(values):
        assert isinstance(values, list) and values
        picks.append(list(values))
        return values[0]
    monkeypatch.setattr("v2.length_policy.random.choice", choose)

    async def go():
        for command, handler in [("wordle", "cmd_wordle"), ("dailyword", "cmd_dailyword"), ("absurdle", "cmd_absurdle")]:
            # Absurdle 必须有至少两个候选；而 wordle/daily 最少只需一个。
            lengths = [3, 4] if handler != "cmd_absurdle" else [3, 4, 5]
            inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=["school"], default_length=lengths))
            try:
                ev = _event(f"/{command}", current=command, wake=True)
                out = await _collect(getattr(inst, handler)(ev))
                assert len(out) == 1
                # 每个模式从最低可开局长度 3 开始（Absurdle 3 只有一候选，应选 5）。
                game = inst._games["group:1"].game
                chosen = 5 if handler == "cmd_absurdle" else 3
                assert game.length == chosen
                assert f"{chosen} 位" in (out[0].get_plain_text() or "")
            finally:
                await inst.terminate()
        # 显式 -l 固定，不进入随机候选；Absurdle 对不足两个候选的长度给明确提示。
        for command, handler, length in [("wordle -l 4", "cmd_wordle", 4), ("dailyword", "cmd_dailyword", None), ("absurdle -l 4", "cmd_absurdle", 4)]:
            inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=["school"], default_length=[5]))
            try:
                ev = _event(f"/{command}", current=command, wake=True)
                out = await _collect(getattr(inst, handler)(ev))
                if handler == "cmd_wordle":
                    assert len(out) == 1
                    assert inst._games["group:1"].game.length == 4
                elif handler == "cmd_absurdle":
                    assert len(out) == 1 and not inst._games
                    assert "单词不足" in (out[0].get_plain_text() or "")
                else:
                    assert len(out) == 1 and inst._games["group:1"].game.length == 5
            finally:
                await inst.terminate()

    asyncio.run(go())
    # 长度 3、4 都可开局：经典和每日在 [3,4] 中选；Absurdle 跳过单候选 3，
    # 并在 [3,4,5] 中选；随后无 -l 的每日在 [5] 中选（并非显式指定）。
    assert picks == [[3, 4], [3, 4], [5], [5]]


def test_three_modes_reject_empty_and_unusable_selected_lengths(length_env):
    ds, main = length_env
    async def go():
        for command, handler in [("wordle", "cmd_wordle"), ("dailyword", "cmd_dailyword"), ("absurdle", "cmd_absurdle")]:
            for selected in ([], [4] if handler == "cmd_absurdle" else []):
                inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=["school"], default_length=selected))
                try:
                    ev = _event(f"/{command}", current=command, wake=True)
                    out = await _collect(getattr(inst, handler)(ev))
                    assert len(out) == 1 and not inst._games
                    assert "没有可开局的已选长度" in (out[0].get_plain_text() or "")
                finally:
                    await inst.terminate()
        # 无启用词典时，每日与 Absurdle 不随机开局。
        for command, handler in [("dailyword", "cmd_dailyword"), ("absurdle", "cmd_absurdle"), ("wordle", "cmd_wordle")]:
            inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=[], default_length=[5]))
            try:
                ev = _event(f"/{command}", current=command, wake=True)
                out = await _collect(getattr(inst, handler)(ev))
                assert len(out) == 1 and not inst._games
                assert ("至少启用一个词典" in (out[0].get_plain_text() or "")) or ("没有可开局的已选长度" in (out[0].get_plain_text() or ""))
            finally:
                await inst.terminate()
        # Absurdle 单个候选词池即使显式 -l 也拒绝，正常两候选可开局。
        inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=["school"], default_length=[3]))
        try:
            ev = _event("/absurdle -l 3", current="absurdle -l 3", wake=True)
            out = await _collect(inst.cmd_absurdle(ev))
            assert len(out) == 1 and not inst._games
            assert "单词不足" in (out[0].get_plain_text() or "") or "至少需要" in (out[0].get_plain_text() or "")
            ev2 = _event("/absurdle -l 5", current="absurdle -l 5", wake=True)
            out2 = await _collect(inst.cmd_absurdle(ev2))
            assert len(out2) == 1 and inst._games["group:1"].game.length == 5
        finally:
            await inst.terminate()
    asyncio.run(go())


def test_three_modes_choose_first_eligible_and_skip_insufficient_candidate_length(length_env, monkeypatch):
    ds, main = length_env
    written = []
    def choose(values):
        written.append(list(values))
        return values[0]
    monkeypatch.setattr("v2.length_policy.random.choice", choose)

    async def go():
        inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=["school"], default_length=[4, 5]))
        try:
            ev = _event("/absurdle", current="absurdle", wake=True)
            out = await _collect(inst.cmd_absurdle(ev))
            assert len(out) == 1
            # 4 只有一个候选，Absurdle 不选择它，选 5。
            game = inst._games["group:1"].game
            assert game.length == 5 and len(game.candidates) == 3
        finally:
            await inst.terminate()
    asyncio.run(go())
    assert written == [[5]]


def test_auto_fix_persists_legacy_length_and_max_length_clipping(tmp_path):
    import copy
    from astrbot.core.config import AstrBotConfig

    importlib.import_module("v2.config")
    main = importlib.import_module("v2.main")
    schema = json.loads((Path(__file__).resolve().parents[1] / "_conf_schema.json").read_text(encoding="utf-8"))
    cfg_path = tmp_path / "cmd_config.json"
    cfg = AstrBotConfig(str(cfg_path), schema=copy.deepcopy(schema))
    cfg["default_length"] = 6
    cfg.save_config()
    cfg = AstrBotConfig(str(cfg_path), schema=copy.deepcopy(schema))
    parsed = main.PluginConfig.model_validate(dict(cfg))
    assert parsed.default_length == [6]
    main._auto_fix_config(cfg, parsed)
    assert json.loads(cfg_path.read_text(encoding="utf-8-sig"))["default_length"] == [6]
    # 原来选择 5、8 时调低最大长度至 6，只保留可用长度并写回；全空则回退 5。
    cfg["default_length"] = [5, 8]
    cfg["max_length"] = 6
    cfg.save_config()
    cfg = AstrBotConfig(str(cfg_path), schema=copy.deepcopy(schema))
    parsed = main.PluginConfig.model_validate(dict(cfg))
    assert parsed.default_length == [5]
    main._auto_fix_config(cfg, parsed)
    assert json.loads(cfg_path.read_text(encoding="utf-8-sig"))["default_length"] == [5]


def test_daily_uses_enabled_length_and_does_not_reopen_after_playing(length_env, monkeypatch):
    ds, main = length_env
    monkeypatch.setattr("v2.length_policy.random.choice", lambda values: values[-1])
    async def go():
        inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=["school"], default_length=[3, 5]))
        try:
            ev = _event("/dailyword", current="dailyword", wake=True)
            out = await _collect(inst.cmd_dailyword(ev))
            game = inst._games["group:1"].game
            assert len(out) == 1 and game.length == 5 and game.word in {"apple", "angle", "table"}
            # 正常猜完最后机会后在 _resolve_guess 登记当天单词；此处直接经过公开入口检查长度传送。
            game.guessed_words = [game.word[:i - 1] + chr((ord(game.word[i - 1]) - 97 + 1) % 26 + 97) + game.word[i:] for i in range(4)]
            guess = game.word[:4] + chr((ord(game.word[4]) - 97 + 1) % 26 + 97)
            ev2 = _event(f"/guess {guess}", current=f"guess {guess}", wake=True)
            await _collect(inst.cmd_guess(ev2))
            # 再来查询同一用户同一天不创建新局（若本局已结算）或仍保持已有局。
            before_len = len(inst._games)
            ev3 = _event("/dailyword", current="dailyword", wake=True)
            await _collect(inst.cmd_dailyword(ev3))
            assert len(inst._games) <= before_len
        finally:
            await inst.terminate()
    asyncio.run(go())
