"""自定义词典：多释义、仅猜测变形和坏文件的隔离。"""

import json
import sqlite3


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
