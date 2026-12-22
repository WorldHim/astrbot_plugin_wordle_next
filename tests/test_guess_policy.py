"""实际开局路径按所用词典或全词典接受自定义词形。"""

import asyncio
import importlib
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
        for command, guess in [("dailyword", "apple"), ("absurdle -l 5", "zebra")]:
            inst = main.WordlePlugin(SimpleNamespace(), Cfg())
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
