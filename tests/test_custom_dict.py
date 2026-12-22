"""自定义词典：多释义、仅猜测变形和坏文件的隔离。"""

import json
import sqlite3

import pytest


def _write(ds, name, data):
    path = ds._CUSTOM_DIR / f"{name}.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def test_legacy_single_meaning_is_preserved(wordle_env):
    ds = wordle_env
    _write(ds, "fruits", {"apple": {"中释": "苹果"}})
    assert "fruits" in ds.get_dic_list()
    assert ds.random_word("fruits", 5) == ("apple", "苹果")


def test_multiple_meanings_are_trimmed_ordered_and_joined(wordle_env):
    ds = wordle_env
    _write(
        ds,
        "bankdict",
        {"bank": {"中释": [" n. 银行；库 ", "n. 岸；堤", "n. 银行；库"]}},
    )
    assert "bankdict" in ds.get_dic_list()
    word, meaning = ds.random_word("bankdict", 4)
    assert word == "bank"
    assert meaning == "n. 银行；库；n. 岸；堤"


def test_missing_or_empty_meaning_uses_existing_placeholder_path(wordle_env):
    ds = wordle_env
    _write(ds, "emptyone", {"grape": {}, "peach": {"中释": ""}})
    assert "emptyone" in ds.get_dic_list()
    assert ds.random_word("emptyone", 5)[1] == ""


def test_meaning_must_not_be_empty_list_or_contain_empty_string(wordle_env, caplog):
    ds = wordle_env
    _write(ds, "empty_list", {"grape": {"中释": []}})
    _write(ds, "empty_item", {"grape": {"中释": ["葡萄", "  "]}})
    _write(ds, "bad_item", {"grape": {"中释": ["葡萄", 12]}})
    _write(ds, "whole", {"grape": {"中释": "葡萄"}})
    names = ds.get_dic_list()
    assert "whole" in names
    assert not {"empty_list", "empty_item", "bad_item"} & set(names)
    logs = caplog.text.lower()
    for name in ("empty_list", "empty_item", "bad_item"):
        assert name in logs


def test_guess_only_entries_can_be_guessed_but_not_selected(wordle_env, monkeypatch):
    ds = wordle_env
    monkeypatch.setattr(ds, "_spell", type("Spell", (), {"unknown": lambda self, ws: {w for w in ws if w != "child"}})())
    _write(
        ds,
        "school",
        {
            "child": {"中释": "孩子"},
            "zyzzyvae": {"中释": "仅供猜测的词形", "可作答案": False},
        },
    )
    assert "school" in ds.get_dic_list()
    for _ in range(10):
        assert ds.random_word("school", 5)[0] == "child"
    with pytest.raises(ValueError):
        ds.random_word("school", 7)
    assert ds.is_valid_guess("zyzzyvae", "school")
    assert ds.is_valid_guess("child", "school")
    assert not ds.is_valid_guess("zyzzyvae", "CET4")
    assert not ds.is_valid_guess("invalid", "school")
    assert ds.is_valid_guess("child")


def test_guess_only_entries_are_excluded_from_daily_and_absurdle_pools(wordle_env, monkeypatch):
    ds = wordle_env
    monkeypatch.setattr(ds, "_spell", type("Spell", (), {"unknown": lambda self, ws: {w for w in ws if w != "child"}})())
    with sqlite3.connect(ds._DB_PATH) as conn:
        conn.execute("DELETE FROM words")
    _write(
        ds,
        "school",
        {
            "child": {"中释": "孩子"},
            "example": {"中释": "例子"},
            "zyzzyvae": {"中释": "仅供猜测的词形", "可作答案": False},
        },
    )
    assert "school" in ds.get_dic_list()
    assert "zyzzyvae" not in ds.words_of_length(None, 7)
    assert "zyzzyvae" not in ds.words_of_length("school", 7)
    # 每日抽样也只从可作答案的行来：仅猜测词不应被别人抽到。
    for _ in range(10):
        word, _meaning = ds.random_word_all(7, 7)
        assert word == "example", "仅猜测词进入了每日词池"
    assert ds.is_valid_guess("zyzzyvae")
    assert ds.is_valid_guess("zyzzyvae", "school")
    assert not ds.is_valid_guess("zyzzyvae", "CET4")
    assert ds.meaning_of("zyzzyvae") == ""


def test_invalid_booleans_and_extra_fields_reject_entire_file(wordle_env, caplog):
    ds = wordle_env
    _write(ds, "strbool", {"apple": {"中释": "苹果", "可作答案": "false"}})
    _write(ds, "intbool", {"apple": {"中释": "苹果", "可作答案": 0}})
    _write(ds, "extra", {"apple": {"中释": "苹果", "词性": "n."}})
    _write(ds, "notobj", {"apple": "苹果"})
    _write(ds, "validone", {"apple": {"中释": "苹果", "可作答案": False}})
    names = ds.get_dic_list()
    assert "validone" in names
    assert not {"strbool", "intbool", "extra", "notobj"} & set(names)
    for name in ("strbool", "intbool", "extra", "notobj"):
        assert name in caplog.text


@pytest.mark.parametrize(
    "data",
    [
        [],
        {"ap ple": {}, "apple": {}},
        {"abcdefghijk": {}, "apple": {}},
        {"apple!": {}, "grape": {}},
        {"APPLE": {}, "apple": {}},
        {"café": {}, "apple": {}},
        {"\n": {}, "apple": {}},
        {"apple": {"中释": "苹果"}, "grape": {"中释": ["葡萄", ""]}},
        {"apple": {"中释": []}},
        {"apple": {"中释": 3}},
        {"apple": {"中释": None}},
    ],
)
def test_malformed_dictionary_does_not_block_other_files(wordle_env, caplog, data):
    ds = wordle_env
    _write(ds, "badfile", data)
    _write(ds, "goodfile", {"apple": {"中释": "苹果"}})
    names = ds.get_dic_list()
    assert "goodfile" in names
    assert "badfile" not in names
    assert "badfile" in caplog.text


def test_broken_json_encoding_and_filename_are_isolated(wordle_env, caplog):
    ds = wordle_env
    (ds._CUSTOM_DIR / "syntax.json").write_text('{"apple":', encoding="utf-8")
    (ds._CUSTOM_DIR / "binary.json").write_bytes(b"\xff\xfe\x00")
    (ds._CUSTOM_DIR / "bad name.json").write_text('{"apple":{}}', encoding="utf-8")
    (ds._CUSTOM_DIR / "bad-name.json").write_text('{"apple":{}}', encoding="utf-8")
    (ds._CUSTOM_DIR / "CET4.json").write_text('{"apple":{"中释":"苹果"}}', encoding="utf-8")
    _write(ds, "good", {"apple": {"中释": "苹果"}})
    names = ds.get_dic_list()
    assert "good" in names
    assert not {"syntax", "binary", "bad name", "bad-name"} & set(names)
    assert ds.random_word("CET4", 4)[0] != "apple"
    logs = caplog.text
    for name in ("syntax", "binary", "bad name", "bad-name", "CET4"):
        assert name in logs


def test_refresh_replaces_changed_invalid_and_deleted_dictionary(wordle_env, caplog):
    ds = wordle_env
    path = _write(ds, "fruits", {"apple": {"中释": "苹果"}})
    assert "fruits" in ds.get_dic_list()
    assert ds.random_word("fruits", 5) == ("apple", "苹果")

    path.write_text(
        json.dumps({"apple": {"中释": ["苹果", "苹果公司"]}}, ensure_ascii=False),
        encoding="utf-8",
    )
    assert "fruits" in ds.refresh_custom_dicts()
    assert ds.random_word("fruits", 5)[1] == "苹果；苹果公司"

    # 坏文件必须清掉旧的可用词典，不能静默沿用数据库里的上一版。
    path.write_text("{broken", encoding="utf-8")
    names = ds.refresh_custom_dicts()
    assert "fruits" not in names
    assert "fruits" not in ds.get_dic_list()
    with sqlite3.connect(ds._DB_PATH) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM custom_words WHERE dict_name='fruits'"
        ).fetchone()[0] == 0
    assert "fruits" in caplog.text

    path.write_text('{"grape":{"中释":"葡萄"}}', encoding="utf-8")
    assert "fruits" in ds.refresh_custom_dicts()
    assert ds.random_word("fruits", 5) == ("grape", "葡萄")
    path.unlink()
    assert "fruits" not in ds.refresh_custom_dicts()
    with sqlite3.connect(ds._DB_PATH) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM custom_words WHERE dict_name='fruits'"
        ).fetchone()[0] == 0


def test_duplicate_exact_json_keys_rejected(wordle_env, caplog):
    ds = wordle_env
    (ds._CUSTOM_DIR / "dupe.json").write_text(
        '{"apple":{"中释":"苹果"},"apple":{"中释":"公司"}}', encoding="utf-8"
    )
    _write(ds, "good", {"apple": {"中释": "苹果"}})
    names = ds.get_dic_list()
    assert "dupe" not in names
    assert "good" in names
    assert "dupe" in caplog.text


def test_plugin_starts_with_bad_file_and_refresh_on_reload(wordle_env, caplog):
    import importlib
    from types import SimpleNamespace

    plugin_main = importlib.import_module("v2.main")

    ds = wordle_env
    path = _write(ds, "fruits", {"apple": {"中释": "苹果"}})
    (ds._CUSTOM_DIR / "broken.json").write_text("[", encoding="utf-8")

    class Cfg(dict):
        def save_config(self, **kwargs):
            self.update(kwargs.get("replace_config", {}))

    first = plugin_main.WordlePlugin(SimpleNamespace(), Cfg())
    assert "fruits" in ds.get_dic_list()
    assert "broken" not in ds.get_dic_list()
    assert ds.random_word("fruits", 5)[1] == "苹果"

    path.write_text('{"grape":{"中释":["葡萄","葡萄树"]}}', encoding="utf-8")
    second = plugin_main.WordlePlugin(SimpleNamespace(), Cfg())
    assert ds.random_word("fruits", 5) == ("grape", "葡萄；葡萄树")
    assert second is not first
