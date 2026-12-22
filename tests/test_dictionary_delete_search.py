"""词典删除保护、配置清理与中英文/三色反馈搜索回归。"""
from __future__ import annotations

import asyncio
import copy
import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest



def _payload(**kw):
    return json.dumps(kw, ensure_ascii=False).encode("utf-8")


def _api(wordle_env):
    main = importlib.import_module("v2.main")
    ds = wordle_env
    registered = []

    class FakeContext:
        def register_web_api(self, route, handler, methods, desc):
            registered.append((route, handler, methods, desc))

    plugin = main.WordlePlugin(FakeContext(), {})
    ui = importlib.import_module("v2.dictionary_ui")
    return main, plugin, ds, ui.DictionaryWebApi(plugin), registered


def _fake_json(handler_or_ui, body):
    async def fake_json(default=None):
        return body
    # handler reads dictionary_ui.request at call time
    handler_or_ui.request = SimpleNamespace(json=fake_json)


def test_delete_uploaded_and_downloaded_dictionary_refreshes_catalog(wordle_env):
    ds = wordle_env
    ds.save_custom_dict("school.json", _payload(apple={"中释": "苹果"}))
    _main, plugin, _ds, handler, _registered = _api(wordle_env)
    try:
        import v2.dictionary_ui as ui
        _fake_json(ui, {"name": "school"})
        result = asyncio.run(handler.delete_dictionary())
        assert result["status"] == "ok"
        assert result["data"]["name"] == "school"
        assert not (ds._CUSTOM_DIR / "school.json").exists()
        assert "school" not in ds.get_dic_list()
        with ds._get_conn() as conn:
            assert conn.execute("SELECT COUNT(*) FROM custom_words WHERE dict_name='school'").fetchone()[0] == 0
        # 下载词典同样可删并在 Release 状态中回到未安装
        ds.save_custom_dict("cet4.json", _payload(grape={"中释": "葡萄"}))
        _fake_json(ui, {"name": "CET4"})
        result = asyncio.run(handler.delete_dictionary())
        assert result["status"] == "ok" and result["data"]["name"] == "cet4"
        assert not (ds._CUSTOM_DIR / "cet4.json").exists()
    finally:
        asyncio.run(plugin.terminate())


@pytest.mark.parametrize("bad", ["../school", "school.json", "a/b", "", None, 42, "scho ol", ".hidden"])
def test_delete_rejects_invalid_or_missing_names_without_touching_files(wordle_env, bad):
    ds = wordle_env
    ds.save_custom_dict("school.json", _payload(apple={"中释": "苹果"}))
    with pytest.raises(ds.DictionaryDeleteError):
        ds.delete_custom_dict(bad)
    assert (ds._CUSTOM_DIR / "school.json").is_file()
    assert ds.random_word("school", 5) == ("apple", "苹果")


def test_delete_restores_file_when_refresh_fails(wordle_env, monkeypatch):
    ds = wordle_env
    original = _payload(apple={"中释": "苹果"})
    ds.save_custom_dict("school.json", original)
    real_refresh = ds.refresh_custom_dicts
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("simulated refresh failure")
        return real_refresh()

    monkeypatch.setattr(ds, "refresh_custom_dicts", flaky)
    with pytest.raises(ds.DictionaryDeleteError, match="已恢复原词典"):
        ds.delete_custom_dict("school")
    assert (ds._CUSTOM_DIR / "school.json").read_bytes() == original
    assert ds.random_word("school", 5) == ("apple", "苹果")
    assert not list(ds._CUSTOM_DIR.glob("*.restore.*"))


def test_delete_refuses_dictionary_used_by_active_games_and_keeps_working(wordle_env, monkeypatch):
    main, plugin, ds, handler, _ = _api(wordle_env)
    import v2.dictionary_ui as ui
    ds.save_custom_dict("school.json", _payload(apple={"中释": "苹果"}, angle={"中释": "角度"}))
    ds.save_custom_dict("fruits.json", _payload(grape={"中释": "葡萄"}, peach={"中释": "桃子"}))
    try:
        plugin._enabled_dicts = ["school", "fruits"]
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_guess_entries import _event, _collect
        ev = _event("/wordle -l 5 -d school", current="wordle -l 5 -d school", wake=True)
        out = asyncio.run(_collect(plugin.cmd_wordle(ev)))
        assert len(out) == 1 and "group:1" in plugin._games
        session = plugin._games["group:1"]
        assert session.dictionary_names == ("school",)
        _fake_json(ui, {"name": "school"})
        blocked = asyncio.run(handler.delete_dictionary())
        assert blocked["status"] == "error" and "结束对局" in blocked["message"]
        assert (ds._CUSTOM_DIR / "school.json").is_file()
        # 未在该对局使用的词典允许删除，且原对局不受影响
        _fake_json(ui, {"name": "fruits"})
        allowed = asyncio.run(handler.delete_dictionary())
        assert allowed["status"] == "ok"
        assert not (ds._CUSTOM_DIR / "fruits.json").exists()
        assert session.game.word in {"apple", "angle"}
        assert ds.is_valid_guess("apple", ["school"])
        # 结束对局后可删除
        plugin._stop_game("group:1")
        _fake_json(ui, {"name": "school"})
        done = asyncio.run(handler.delete_dictionary())
        assert done["status"] == "ok"
    finally:
        asyncio.run(plugin.terminate())


def test_delete_cleans_runtime_and_persisted_enabled_selection(wordle_env):
    import v2.dictionary_ui as ui
    from astrbot.core.config import AstrBotConfig

    ds = wordle_env
    main = importlib.import_module("v2.main")
    schema = json.loads((Path(__file__).resolve().parents[1] / "_conf_schema.json").read_text(encoding="utf-8"))
    cfg_path = ds._CUSTOM_DIR.parents[3] / "cmd_config.json"
    cfg = AstrBotConfig(str(cfg_path), schema=copy.deepcopy(schema))
    plugin = main.WordlePlugin(SimpleNamespace(), cfg)
    try:
        ds.save_custom_dict("school.json", _payload(apple={"中释": "苹果"}))
        ds.save_custom_dict("fruits.json", _payload(grape={"中释": "葡萄"}))
        plugin._enabled_dicts = ["school", "fruits"]
        cfg["default_dict"] = ["school", "fruits"]
        cfg.save_config()
        handler = ui.DictionaryWebApi(plugin)
        old_enabled = ["school", "fruits"]
        _fake_json(ui, {"name": "school"})
        res = asyncio.run(handler.delete_dictionary())
        assert res["status"] == "ok" and res["data"]["config_saved"] is True
        assert plugin._enabled_dicts == ["fruits"] and old_enabled == ["school", "fruits"]
        assert cfg["default_dict"] == ["fruits"]
        reloaded = AstrBotConfig(str(cfg_path), schema=copy.deepcopy(schema))
        assert reloaded["default_dict"] == ["fruits"]
        assert "school" not in cfg.schema["default_dict"]["options"]
        assert "fruits" in cfg.schema["default_dict"]["options"]
        # 删除未启用的词典不改写配置为默认 []
        ds.save_custom_dict("animals.json", _payload(tiger={"中释": "老虎"}))
        _fake_json(ui, {"name": "animals"})
        res = asyncio.run(handler.delete_dictionary())
        assert res["status"] == "ok" and cfg["default_dict"] == ["fruits"]
    finally:
        asyncio.run(plugin.terminate())


def test_delete_succeeds_with_warning_when_config_cannot_persist(wordle_env):
    ds = wordle_env
    import v2.dictionary_ui as ui
    main = importlib.import_module("v2.main")
    plugin = main.WordlePlugin(SimpleNamespace(), {})
    class _Unsaveable(dict):
        pass
    plugin.config = _Unsaveable(default_dict=["school"])
    ds.save_custom_dict("school.json", _payload(apple={"中释": "苹果"}))
    plugin._enabled_dicts = ["school"]
    handler = ui.DictionaryWebApi(plugin)
    _fake_json(ui, {"name": "school"})
    res = asyncio.run(handler.delete_dictionary())
    assert res["status"] == "ok" and res["data"]["config_saved"] is False
    assert "手动取消勾选" in res["data"]["warning"]
    assert plugin._enabled_dicts == [] and not (ds._CUSTOM_DIR / "school.json").exists()


def _seed_search_dict(ds):
    ds.save_custom_dict("school.json", _payload(
        apple={"中释": "苹果"},
        angle={"中释": "角度"},
        ample={"中释": "充足的"},
        apply={"中释": "申请；应用"},
        crane={"中释": "起重机", "可作答案": False},
        grape={"中释": "葡萄"},
    ))


def test_search_substring_chinese_english_case_escape_and_filters(wordle_env):
    ds = wordle_env
    _seed_search_dict(ds)
    all_items = ds.search_dictionary_entries("school")
    assert all_items["total"] == 6 and all_items["page"] == 1
    words = [e["word"] for e in all_items["entries"]]
    assert words == sorted(words)
    # 英文子串大小写不敏感；中文子串
    assert {e["word"] for e in ds.search_dictionary_entries("school", query="PL")["entries"]} >= {"apple", "apply", "ample"}
    assert {e["word"] for e in ds.search_dictionary_entries("school", query="苹果")["entries"]} == {"apple"}
    # 英文释义子串也能命中
    ds.save_custom_dict("fruits.json", _payload(grape={"中释": "a sweet fruit"}))
    assert [e["word"] for e in ds.search_dictionary_entries("fruits", query="FRUIT")["entries"]] == ["grape"]
    # % 与 _ 按字面量处理（词典格式仅允许字母数字，直接写库验证 LIKE 转义）
    with ds._get_conn() as conn:
        conn.execute(
            "INSERT INTO custom_words (dict_name, word, meaning, length, answerable) VALUES (?,?,?,?,?)",
            ("school", "a%b", "百分号_词", 3, 1),
        )
    assert [e["word"] for e in ds.search_dictionary_entries("school", query="%")["entries"]] == ["a%b"]
    assert ds.search_dictionary_entries("school", query="_")["total"] == 1  # 字面量下划线命中释义
    assert ds.search_dictionary_entries("school", query="百分号_")["total"] == 1
    # 长度、类型及组合
    assert ds.search_dictionary_entries("school", length=5)["total"] == 6
    assert [e["word"] for e in ds.search_dictionary_entries("school", kind="guess_only")["entries"]] == ["crane"]
    assert [e["word"] for e in ds.search_dictionary_entries("school", kind="answerable", length=5)["entries"]] == sorted(["apple", "angle", "ample", "apply", "grape"])
    assert ds.search_dictionary_entries("school", query="起重机", kind="answerable")["total"] == 0
    # 词典隔离：school 与 fruits 互不串词
    assert [e["word"] for e in ds.search_dictionary_entries("fruits")["entries"]] == ["grape"]


def test_search_pagination_boundaries_and_validation(wordle_env):
    ds = wordle_env
    _seed_search_dict(ds)
    page1 = ds.search_dictionary_entries("school", page=1, page_size=3)
    page2 = ds.search_dictionary_entries("school", page=2, page_size=3)
    page3 = ds.search_dictionary_entries("school", page=3, page_size=3)
    assert page1["total"] == 6 and page1["total_pages"] == 2
    assert len(page1["entries"]) == 3 and len(page2["entries"]) == 3 and len(page3["entries"]) == 0
    assert page3["entries"] == []
    assert {e["word"] for p in (page1, page2) for e in p["entries"]} == {e["word"] for e in ds.search_dictionary_entries("school")["entries"]}
    beyond = ds.search_dictionary_entries("school", page=99, page_size=50)
    assert beyond["entries"] == [] and beyond["total"] == 6 and beyond["total_pages"] == 1
    for kwargs in (
        {"length": 2}, {"length": 11}, {"length": "x"}, {"kind": "bad"},
        {"page": 0}, {"page": "x"}, {"page_size": 0}, {"page_size": 101},
        {"query": 123}, {"query": "x" * 101},
    ):
        with pytest.raises(ds.DictionarySearchError):
            ds.search_dictionary_entries("school", **kwargs)
    with pytest.raises(ds.DictionarySearchError):
        ds.search_dictionary_entries("missing")
    with pytest.raises(ds.DictionaryDeleteError):
        ds._resolve_installed_dictionary("../x")


def test_feedback_pattern_matches_game_engine_including_duplicate_letters(wordle_env):
    ds = wordle_env
    from v2.engine import _pattern
    ds.save_custom_dict("school.json", _payload(
        ample={"中释": "充足的"}, apple={"中释": "苹果"}, angle={"中释": "角度"},
        maple={"中释": "枫树"}, trail={"中释": "小径"},
    ))
    # 猜 apple：对 ample 的反馈（两遍扫描）是 绿/灰/绿/绿/绿：第二个 p 不重复标黄
    states = list(_pattern("apple", "ample"))
    assert states == [0, 2, 0, 0, 0]
    res = ds.search_dictionary_entries("school", pattern={"guess": "apple", "states": states})
    assert [e["word"] for e in res["entries"]] == ["ample"]
    assert res["length"] == 5 and res["pattern"]["guess"] == "apple"
    # 猜 angle：angle 全绿；其它词有对应黄/灰
    assert _pattern("angle", "apple") == (0, 2, 2, 0, 0)
    res = ds.search_dictionary_entries("school", pattern={"guess": "angle", "states": [0, 2, 2, 0, 0]})
    assert [e["word"] for e in res["entries"]] == ["ample", "apple"]
    res = ds.search_dictionary_entries("school", pattern={"guess": "trail", "states": [2, 2, 1, 2, 1]})
    assert [e["word"] for e in res["entries"]] == ["ample", "angle", "apple", "maple"]
    # 反馈与中文关键词 AND 组合，并支持分页
    res = ds.search_dictionary_entries("school", query="苹果", pattern={"guess": "apple", "states": [0, 0, 0, 0, 0]})
    assert [e["word"] for e in res["entries"]] == ["apple"]
    res = ds.search_dictionary_entries("school", pattern={"guess": "trail", "states": [2, 2, 1, 2, 1]}, page=2, page_size=2)
    assert res["total"] == 4 and res["page"] == 2 and len(res["entries"]) == 2
    # 与长度冲突、非法 pattern
    for pat in (
        {"guess": "apple", "states": [0, 0, 0, 0]},
        {"guess": "app1e", "states": [0, 0, 0, 0, 0]},
        {"guess": "ap", "states": [0, 0]},
        {"guess": "apple", "states": [0, 0, 3, 0, 0]},
        {"guess": "apple", "states": [True, 0, 0, 0, 0]},
        "bad",
    ):
        with pytest.raises(ds.DictionarySearchError):
            ds.search_dictionary_entries("school", pattern=pat)
    with pytest.raises(ds.DictionarySearchError):
        ds.search_dictionary_entries("school", length=4, pattern={"guess": "apple", "states": [0, 0, 0, 0, 0]})
    # 无 pattern / 空 pattern 与普通浏览一致
    assert ds.search_dictionary_entries("school", pattern={})["total"] == 5
    assert ds.search_dictionary_entries("school", pattern=None)["total"] == 5


def test_search_and_delete_routes_registered(wordle_env):
    _main, plugin, _ds, _handler, registered = _api(wordle_env)
    try:
        paths = {route for route, *_ in registered}
        assert any(p.endswith("/dictionaries/search") for p in paths)
        assert any(p.endswith("/dictionaries/delete") for p in paths)
    finally:
        asyncio.run(plugin.terminate())


def test_ui_page_contains_delete_and_feedback_search_controls(wordle_env):
    """页面静态结构与内嵌脚本：三色反馈、确认弹窗、搜索筛选与分页、官方路径文案。"""
    page = (Path(__file__).resolve().parents[1] / "views" / "dictionaries" / "index.html").read_text(encoding="utf-8")
    for needle in (
        'id="search-form"', 'id="search-dictionary"', 'id="search-query"', 'id="search-length"',
        'id="search-kind"', 'id="search-page-size"', 'id="feedback-guess"', 'id="feedback-tiles"',
        'id="feedback-reset"', 'id="page-prev"', 'id="page-next"', 'id="page-info"',
        'id="confirm-backdrop"', 'id="confirm-cancel"', 'id="confirm-delete"', "api/dictionaries/search",
        "api/dictionaries/delete", "syncSearchDictionaries", "runSearch", "deleteOne",
    ):
        assert needle in page, needle
    # iframe sandbox 不含 allow-modals：确认必须用页面内弹窗而不是 window.confirm
    script = page.split("<script>", 1)[1]
    assert "window.confirm(" not in script
    assert "绿：位置正确" in page and "黄：字母正确但位置不对" in page and "灰：字母不正确" in page
    for length in ("3", "4", "5", "6", "7", "8", "9", "10"):
        assert f'<option value="{length}">' in page
    assert "wordle_data/custom_dict/" not in page
    assert "data/plugin_data/astrbot_plugin_wordle_next/custom_dict/" in page


def test_search_api_route_payload_and_errors(wordle_env):
    import v2.dictionary_ui as ui
    _main, plugin, ds, handler, _registered = _api(wordle_env)
    ds.save_custom_dict("school.json", _payload(apple={"中释": "苹果"}, ample={"中释": "充足的"}, crane={"中释": "起重机"}))
    try:
        _fake_json(ui, {"dictionary": "school", "q": "苹果", "page": 1})
        res = asyncio.run(handler.search_dictionary())
        assert res["status"] == "ok" and [e["word"] for e in res["data"]["entries"]] == ["apple"]
        _fake_json(ui, {"dictionary": "school", "pattern": {"guess": "crane", "states": [2, 2, 1, 2, 0]}})
        res = asyncio.run(handler.search_dictionary())
        assert res["status"] == "ok" and {e["word"] for e in res["data"]["entries"]} == {"ample", "apple"}
        _fake_json(ui, {"dictionary": "missing"})
        res = asyncio.run(handler.search_dictionary())
        assert res["status"] == "error" and "不存在" in res["message"]
        _fake_json(ui, {"dictionary": "school", "pattern": {"guess": "abc", "states": [0, 0, 0]}, "length": 5})
        res = asyncio.run(handler.search_dictionary())
        assert res["status"] == "error" and "不一致" in res["message"]
        _fake_json(ui, {"dictionary": "school", "page": "not-a-number"})
        res = asyncio.run(handler.search_dictionary())
        assert res["status"] == "error" and "page" in res["message"]
        _fake_json(ui, {"dictionary": "school", "page_size": 10000})
        res = asyncio.run(handler.search_dictionary())
        assert res["status"] == "error"
    finally:
        asyncio.run(plugin.terminate())


def test_delete_api_always_restores_button_state_on_error(wordle_env):
    """删除未知词典返回可读错误；页面以错误提示保留按钮。server 侧应返回 status=error。"""
    import v2.dictionary_ui as ui
    _main, plugin, ds, handler, _registered = _api(wordle_env)
    try:
        _fake_json(ui, {"name": "notinstalled"})
        res = asyncio.run(handler.delete_dictionary())
        assert res["status"] == "error" and "不存在" in res["message"]
    finally:
        asyncio.run(plugin.terminate())
