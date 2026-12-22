"""保留显式 /guess 的提交流程，允许安全地抽取共用实现。"""

import asyncio
import time

from test_guess_entries import _collect, _event, _images, runtime  # noqa: F401


def _game(main, word="apple"):
    valid = {"apple", "grape", "peach", "hint"}
    return main.Wordle(word, "苹果", is_valid=lambda w: w in valid)


def test_explicit_guess_accepts_word_and_starts_timer(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = _game(main)
        before = time.time()
        inst._games["group:1"] = main.GameSession(game=game, start_ts=before, umo="group:1")
        ev = _event("/guess grape", current="guess grape", wake=True)
        out = await _collect(inst.cmd_guess(ev))
        assert len(out) == 1
        assert _images(out[0])
        assert game.guessed_words == ["grape"]
        assert inst._games["group:1"].start_ts >= before
        inst._stop_game("group:1")

    asyncio.run(go())


def test_explicit_guess_reports_missing_argument(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        inst._games["group:1"] = main.GameSession(game=_game(main), start_ts=time.time())
        ev = _event("/guess", current="guess", wake=True)
        out = await _collect(inst.cmd_guess(ev))
        assert [r.get_plain_text() for r in out] == ["请发送 /g <单词>，例如 /g apple"]
        assert inst._games["group:1"].game.guessed_words == []

    asyncio.run(go())


def test_explicit_guess_rejects_wrong_length(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        before = time.time()
        # 必须覆盖长度检查，而不是只走到合法性检查；此处用另一个英语单词。
        inst._games["group:1"] = main.GameSession(game=_game(main, "test"), start_ts=before)
        ev = _event("/guess other", current="guess other", wake=True)
        out = await _collect(inst.cmd_guess(ev))
        assert [r.get_plain_text() for r in out] == ["单词长度应为 4 位，请再猜。"]
        assert inst._games["group:1"].game.guessed_words == []

    asyncio.run(go())


def test_explicit_guess_duplicate_and_illegal_do_not_restart_timer(runtime):  # noqa: F811
    main, inst = runtime

    async def go():
        game = _game(main)
        game.guessed_words.append("grape")
        before = time.time()
        inst._games["group:1"] = main.GameSession(game=game, start_ts=before)
        for guess in ("grape", "zzzzz"):
            ev = _event(f"/guess {guess}", current=f"guess {guess}", wake=True)
            out = await _collect(inst.cmd_guess(ev))
            assert len(out) == 1
            assert inst._games["group:1"].start_ts == before

    asyncio.run(go())
