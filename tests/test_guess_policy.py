"""实际开局路径按所用词典或全词典接受自定义词形。"""

import asyncio
import importlib
import json
from types import SimpleNamespace

from test_guess_entries import Cfg, _collect, _event


def test_classic_binds_chosen_custom_dict_and_accepts_guess_only_form(monkeypatch, wordle_env):
    ds = wordle_env
    main = importlib.import_module("v2.main")
    with ds._get_conn() as conn:
        conn.execute("DELETE FROM words")
    # 禁用系统拼写表，证明仅有 own 词典收录的规范词也可开局与猜测。
    monkeypatch.setattr(ds, "legal_word", lambda word: False)
    (ds._CUSTOM_DIR / "school.json").write_text(
        '{"apple":{"中释":"苹果"},"zebra":{"中释":"仅供猜测的词形","可作答案":false}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(main, "record_word", lambda *_: None)
    monkeypatch.setattr(main, "render_board_image", lambda *_: b"PNG")

    async def go():
        inst = main.WordlePlugin(SimpleNamespace(), Cfg())
        try:
            ev = _event("/wordle -d school", current="wordle -d school", wake=True)
            assert len(await _collect(inst.cmd_wordle(ev))) == 1
            game = inst._games["group:1"].game
            assert game.word == "apple"
            out = await _collect(inst.automatic_guess(_event("zebra")))
            assert len(out) == 1
            assert "不是合法" not in (out[0].get_plain_text() or "")
            assert game.guessed_words == ["zebra"]
        finally:
            await inst.terminate()

    asyncio.run(go())


def test_daily_and_absurdle_use_all_configured_dictionaries(wordle_env, monkeypatch):
    ds = wordle_env
    main = importlib.import_module("v2.main")
    with ds._get_conn() as conn:
        conn.execute("DELETE FROM words")
    (ds._CUSTOM_DIR / "school.json").write_text(
        '{"apple":{"中释":"苹果"},"angle":{"中释":"角度"},"zebra":{"中释":"仅供猜测的词形","可作答案":false}}', encoding="utf-8"
    )
    monkeypatch.setattr(ds, "legal_word", lambda word: False)
    monkeypatch.setattr(main, "record_word", lambda *_: None)
    monkeypatch.setattr(main, "render_board_image", lambda *_: b"PNG")

    async def go():
        # 多选配置 ''school'' 同时限制每日与 Absurdle；不选则无词池。
        for command, guess in [("dailyword", "apple"), ("absurdle -l 5", "zebra")]:
            inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=["school"]))
            try:
                ev = _event(f"/{command}", current=command, wake=True)
                out = await _collect(
                    inst.cmd_dailyword(ev) if command == "dailyword" else inst.cmd_absurdle(ev)
                )
                assert len(out) == 1
                ev2 = _event(guess)
                out = await _collect(inst.automatic_guess(ev2))
                assert len(out) == 1
                assert "不是合法" not in (out[0].get_plain_text() or "")
                if command.startswith("absurdle"):
                    assert inst._games["group:1"].game.guessed_words == ["zebra"]
            finally:
                await inst.terminate()
        # 未启用的词典即便仍在内存缓存里，也不能进入勾选集合的答案池。
        for command in ("wordle", "dailyword", "absurdle -l 5", "wordle -l 5"):
            inst = main.WordlePlugin(
                SimpleNamespace(),
                Cfg(default_dict=["CET4"], default_length=[4, 5]),
            )
            try:
                ev = _event(f"/{command}", current=command, wake=True)
                out = await _collect(
                    inst.cmd_wordle(ev) if command in ("wordle", "wordle -l 5") else inst.cmd_dailyword(ev) if command == "dailyword" else inst.cmd_absurdle(ev)
                )
                assert len(out) >= 1
                text = "\n".join(r.get_plain_text() or "" for r in out)
                assert not inst._games
                assert "CET4" in text or "没有可开局的已选长度" in text or "不存在长度为" in text or "已选词典中没有长度为" in text
            finally:
                await inst.terminate()

    asyncio.run(go())


def test_guess_only_word_cannot_start_actual_wordle_game(wordle_env, monkeypatch):
    ds = wordle_env
    main = importlib.import_module("v2.main")
    with ds._get_conn() as conn:
        conn.execute("DELETE FROM words")
    (ds._CUSTOM_DIR / "school.json").write_text(
        '{"apple":{"中释":"苹果"},"zyzzyvae":{"中释":"仅供猜测的词形","可作答案":false}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(ds, "legal_word", lambda word: False)
    monkeypatch.setattr(main, "render_board_image", lambda *_: b"PNG")
    monkeypatch.setattr(main, "record_word", lambda *_: None)

    async def go():
        inst = main.WordlePlugin(SimpleNamespace(), Cfg())
        try:
            ev = _event("/wordle -d school -l 7", current="wordle -d school -l 7", wake=True)
            out = await _collect(inst.cmd_wordle(ev))
            assert "不存在长度为 7" in out[0].get_plain_text()
            assert not inst._games
        finally:
            await inst.terminate()

    asyncio.run(go())


def test_config_normalizes_multi_select_and_legacy_string():
    from v2.config import PluginConfig
    assert PluginConfig().default_dict == ["CET4"]
    legacy = PluginConfig(default_dict="CET6")
    assert legacy.default_dict == ["CET6"]
    multi = PluginConfig(default_dict=["CET4", " school ", "CET4", "CET6"])
    assert multi.default_dict == ["CET4", "school", "CET6"]
    assert PluginConfig(default_dict=[]).default_dict == []
    assert PluginConfig(default_dict=None).default_dict == ["CET4"]
    assert PluginConfig(default_dict={"CET4": True}).default_dict == ["CET4"]
    assert PluginConfig(default_dict=["CET4", 7, " ", ""]).default_dict == ["CET4"]
    assert PluginConfig(default_dict=[" ", 7]).default_dict == ["CET4"]
    # 不因空列表误回退，用户明确取消全部选择应显示提示。
    assert PluginConfig(default_dict=[]).default_dict == []


def test_default_wordle_uses_only_selected_dictionaries(wordle_env, monkeypatch):
    ds = wordle_env
    main = importlib.import_module("v2.main")
    with ds._get_conn() as conn:
        conn.execute("DELETE FROM words")
    (ds._CUSTOM_DIR / "school.json").write_text(
        json.dumps({"apple": {"中释": "苹果"}, "angle": {"中释": "角度"}}), encoding="utf-8"
    )
    (ds._CUSTOM_DIR / "fruits.json").write_text(
        json.dumps({"grape": {"中释": "葡萄"}, "peach": {"中释": "桃子"}}), encoding="utf-8"
    )
    monkeypatch.setattr(ds, "legal_word", lambda word: False)
    monkeypatch.setattr(main, "record_word", lambda *_: None)
    monkeypatch.setattr(main, "render_board_image", lambda *_: b"PNG")
    async def go():
        for _ in range(4):
            inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=["school"]))
            try:
                ev = _event("/wordle", current="wordle", wake=True)
                out = await _collect(inst.cmd_wordle(ev))
                assert len(out) == 1 and inst._games["group:1"].game.word in {"apple", "angle"}
                await inst.terminate()
            except Exception:
                raise
        inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=["school"]))
        try:
            ev = _event("/wordle -d fruits", current="wordle -d fruits", wake=True)
            out = await _collect(inst.cmd_wordle(ev))
            assert len(out) == 1 and inst._games["group:1"].game.word in {"grape", "peach"}
            # 显式 -d 时按 chosen dictionary 校验猜词，而不是仅 selected 集合。
            # school 独有词不应能在 fruits 对局里提交。
            assert not ds.is_valid_guess("apple", "fruits")
        finally:
            await inst.terminate()
        # 明确空选择时不静默回退 CET4，三个模式均不创建对局。
        for command in ("wordle", "dailyword", "absurdle -l 5"):
            inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=[]))
            try:
                ev = _event(f"/{command}", current=command, wake=True)
                out = await _collect(inst.cmd_wordle(ev) if command == "wordle" else inst.cmd_dailyword(ev) if command == "dailyword" else inst.cmd_absurdle(ev))
                assert len(out) == 1 and not inst._games
            finally:
                await inst.terminate()
        # 选择不存在的词典也不会悄悄退回 CET4；Absurdle 显式 -l 也不应误用未选词典。
        inst = main.WordlePlugin(
            SimpleNamespace(), Cfg(default_dict=["missing"], default_length=[5])
        )
        try:
            for command in ("wordle", "dailyword", "absurdle", "absurdle -l 5"):
                ev = _event(f"/{command}", current=command, wake=True)
                out = await _collect(
                    inst.cmd_wordle(ev)
                    if command == "wordle"
                    else inst.cmd_dailyword(ev)
                    if command == "dailyword"
                    else inst.cmd_absurdle(ev)
                )
                assert len(out) == 1 and not inst._games
        finally:
            await inst.terminate()

    asyncio.run(go())


def test_dictionary_scope_also_restricts_guess_validation_for_all_modes(wordle_env, monkeypatch):
    ds = wordle_env
    main = importlib.import_module("v2.main")
    with ds._get_conn() as conn:
        conn.execute("DELETE FROM words")
    (ds._CUSTOM_DIR / "school.json").write_text(
        json.dumps({"apple": {"中释": "苹果"}, "angle": {"中释": "角度"}, "zebra": {"中释": "猜词形", "可作答案": False}}),
        encoding="utf-8",
    )
    (ds._CUSTOM_DIR / "fruits.json").write_text(
        json.dumps({"grape": {"中释": "葡萄"}, "peach": {"中释": "桃子"}}), encoding="utf-8"
    )
    monkeypatch.setattr(ds, "legal_word", lambda word: False)
    monkeypatch.setattr(main, "record_word", lambda *_: None)
    monkeypatch.setattr(main, "render_board_image", lambda *_: b"PNG")

    async def go(command, guess, selected):
        inst = main.WordlePlugin(SimpleNamespace(), Cfg(default_dict=selected))
        try:
            ev = _event(f"/{command}", current=command, wake=True)
            out = await _collect(
                inst.cmd_wordle(ev) if command == "wordle"
                else inst.cmd_dailyword(ev) if command == "dailyword"
                else inst.cmd_absurdle(ev)
            )
            assert len(out) == 1
            game = inst._games["group:1"].game
            bad = "grape" if selected == ["school"] else "apple"
            out2 = await _collect(inst.automatic_guess(_event(bad)))
            assert "不是合法" in out2[0].get_plain_text() and not game.guessed_words
            good = "zebra" if command == "absurdle" else selected[0] == "school" and "apple" or "peach"
            out3 = await _collect(inst.automatic_guess(_event(good)))
            assert "不是合法" not in out3[0].get_plain_text() and game.guessed_words == [good]
        finally:
            await inst.terminate()

    async def main_go():
        for command in ("wordle", "dailyword", "absurdle -l 5"):
            await go(command, "grape", ["school"])
        await go("wordle", "grape", ["fruits"])
    asyncio.run(main_go())
