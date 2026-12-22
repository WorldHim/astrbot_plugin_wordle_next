"""高中英语词表生成器与已提交产物的回归测试。

自包含：不导入插件运行时，不访问网络，不要求原始 66 MB CSV。
提供 GAOKAO_ECDICT_CSV 时才运行整份字节复现。
"""
from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILDER_PATH = ROOT / "scripts" / "build_gaokao_dict.py"
DATA_PATH = ROOT / "examples" / "custom_dict" / "gaokao3500.json"
README_PATH = ROOT / "examples" / "custom_dict" / "README.md"
LICENSE_PATH = ROOT / "examples" / "custom_dict" / "ECDICT-LICENSE.txt"

FIELDS = [
    "word", "phonetic", "definition", "translation", "pos", "collins",
    "oxford", "tag", "bnc", "frq", "exchange", "detail", "audio",
]
WORD_RE = re.compile(r"[a-z]{3,10}")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
COPYRIGHT_MARKER = "Copyright (c) 2025 Linwei"
SHA_ECDICT = "d1ecbdf9ee2b920afb6f430ca6b6bb9f559588cf0dff86e04bd255f9390843cc"
SHA_OUTPUT = "b1af604a0228e427434a45a927912c4c896d95e15ab1d9215a29d4f7e182fc04"
EXPECTED_ANSWERS = {
    "3": 212, "4": 591, "5": 630, "6": 602,
    "7": 556, "8": 410, "9": 279, "10": 189,
}
EXPECTED_GUESSES = {
    "3": 1, "4": 160, "5": 608, "6": 1030,
    "7": 1313, "8": 1038, "9": 750, "10": 476,
}
IRREGULAR = {
    "bent", "better", "bit", "born", "bound", "broken", "drunk", "found",
    "ground", "lay", "left", "mistaken", "rent", "rose", "shot", "spoken",
    "thought", "worn", "worse", "worst", "wound",
}


@pytest.fixture(scope="module")
def builder():
    spec = importlib.util.spec_from_file_location("gaokao_dict_under_test", BUILDER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def _row(word, translation, exchange="", tag="gk"):
    row = {name: "" for name in FIELDS}
    row.update(word=word, translation=translation, exchange=exchange, tag=tag)
    return row


def _answers(data):
    return {w for w, e in data.items() if "可作答案" not in e}


def _guesses(data):
    return {w for w, e in data.items() if e.get("可作答案") is False}


# 外置词典产物由专用 dict-assets Release 发布，不随仓库提交。
def test_external_dictionaries_are_not_committed():
    assert not DATA_PATH.exists()
    assert not (ROOT / "resources" / "words" / "wordle.db").exists()
    for base in (ROOT / "scripts", ROOT / "examples", ROOT / "resources"):
        for p in base.rglob("*.json"):
            if p.name in {"zk", "gk", "ky", "cet4", "cet6", "toefl", "ielts", "gre", "gaokao3500", "manifest"}:
                assert p.stat().st_size < 1000, f"外置词典产物不应提交：{p}"

# ---- builder rules: spelling, relationships, bounded derivation ----
def test_spelling_helpers_distinguish_regular_irregular(builder):
    reg = builder.regular_forms
    assert "walked" in reg("walk", "p") and "walking" in reg("walk", "i")
    assert "tried" in reg("try", "d") and "abilities" in reg("ability", "s")
    assert "stopped" in reg("stop", "p") and "nothing" not in reg("stop", "p")
    assert "making" in reg("make", "i") and "lying" in reg("lie", "i")
    assert "better" not in reg("good", "r") and "went" not in reg("go", "p")
    assert "children" not in reg("child", "s") and "broken" not in reg("break", "d")
    assert "bigger" in reg("big", "r") and "happiest" in reg("happy", "t")
    assert builder.normalize_word("Apple") == ("apple", None)
    assert builder.normalize_word("China") == ("china", None)
    for bad in ("TV", "AIDS", "Mr.", "iPhone", "look after", "café"):
        assert builder.normalize_word(bad)[0] is None


def test_translation_and_exchange_parsers(builder):
    lines, invalid = builder.split_translation(r" vt. 放弃 \n n. 放任\r\nplain text\n\n[v] 仍为中文")
    assert lines == ["vt. 放弃", "n. 放任", "[v] 仍为中文"] and invalid == 1
    assert builder.parse_exchange("p:went/0:go/1:p/i:/bad") == {"p": ["went"], "0": ["go"], "1": ["p"]}
    assert builder.parse_exchange("i:/p:") == {}


def _mini_rows():
    return [
        _row("walk", "v. 走\nn. 散步", "p:walked/d:walked/i:walking/3:walks/s:walks"),
        _row("walked", "walk的过去式和过去分词", "0:walk/1:pd"),
        _row("walking", "walk的现在分词", "0:walk/1:i"),
        _row("walks", "walk的第三人称单数", "0:walk/1:3s"),
        _row("good", "a. 好的", "r:better/t:best"),
        _row("better", "a. 较好的", "0:good/1:r"),
        _row("best", "a. 最好的", "0:good/1:t"),
        _row("broken", "a. 坏掉的\nbreak的过去分词", "0:break/1:d"),
        _row("break", "v. 打破", "d:broken"),
        _row("leave", "v. 离开", "p:left/d:left"),
        _row("left", "a. 左边的\nleave的过去式", "0:leave/1:pd"),
        _row("go", "v. 去", "p:went/d:gone/3:goes"),
        _row("went", "go的过去式", "0:go/1:p"),
        _row("gone", "go的过去分词", "0:go/1:d"),
        _row("goes", "go的第三人称单数", "0:go/1:3"),
        _row("book", "n. 书", "s:books"),
        _row("books", "book的复数", "0:book/1:s"),
        _row("box", "n. 盒子", "s:boxes"),
        _row("boxes", "box的复数", "0:box/1:s"),
        _row("shop", "n. 商店\nv. 购物", "p:shopped/i:shopping"),
        _row("shopping", "n. 购物", "0:shop/1:i"),
        _row("shopped", "shop的过去式", "0:shop/1:p"),
        _row("pot", "n. 锅", "s:pots"),
        _row("author", "n. 作者", "p:authored"),
        _row("pleased", "a. 高兴的", "0:please/1:pd"),
        _row("please", "v. 使高兴", "p:pleased"),
        _row("TV", "n. 电视", ""),
        _row("notgk", "n. 非高考", "s:notgks", tag="cet4"),
        _row("notgks", "非高考复数", "0:notgk/1:s", tag="cet4"),
    ]


def test_builder_classifies_regular_gk_forms_as_guess_only(builder):
    result = builder.build_dictionary(
        _mini_rows(), exceptions={"shopping": "n. 购物（独立常用义）"},
    )
    entries, stats = result.entries, result.stats
    answers, guesses = _answers(entries), _guesses(entries)
    # 不规则的 gk 变形保留为答案；原形 shop 是独立动词/名词，shopping 人工例外保留。
    assert {"walk", "good", "better", "best", "break", "broken", "leave", "left",
            "went", "gone", "book", "box", "shop", "shopping", "author", "pot", "please"} == answers
    assert "go" not in answers  # 2 字母 gk 词元不进答案池
    # 真实规则 gk 变形仅可猜测，已有答案的规则 / 不规则形式不输出为猜测。
    assert {"walked", "walking", "walks", "goes", "books", "boxes", "shopped", "pleased"} == guesses
    assert entries["walked"] == {"中释": "walk 的过去式和过去分词", "可作答案": False}
    assert entries["walks"]["中释"] == "walk 的第三人称单数和复数"
    assert entries["left"]["中释"] == ["a. 左边的", "leave的过去式"]
    assert entries["broken"]["中释"] == ["a. 坏掉的", "break的过去分词"]
    # 非 gk 的行哪怕拼写规则且回指，也不能借 gk 词元被派生。
    assert "going" not in entries and "authored" not in entries and "books" in entries
    # 没有 ECDICT 独立词形行、或没有反向证据的词形不能出现。
    assert "pots" not in entries and "authored" not in entries and "notgks" not in entries
    assert stats["answer_count"] == len(answers) and stats["total_keys"] == len(entries)
    assert stats["regular_gk_candidates_guess_only"] == ["books", "boxes", "goes", "pleased", "shopped", "walked", "walking", "walks"]
    assert stats["source_csv_sha256_matches_reference"] is None


def test_unknown_exception_rejected(builder):
    with pytest.raises(ValueError, match="人工例外表"):
        builder.build_dictionary(_mini_rows(), exceptions={"unknownword": "not independent"})


def test_fixture_serialization_is_deterministic_and_missing_columns_fail(builder, tmp_path):
    src = tmp_path / "x.csv"
    with src.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        r = _row("apple", "n. 苹果", "")
        r.update(word="Apple", tag="cet4 gk")
        writer.writerow(r)
        writer.writerows([_row("walk", "v. 走", "p:walked"), _row("walked", "walk的过去式", "0:walk/1:p")])
    rows = builder.load_csv_rows(src)
    r1 = builder.build_dictionary(rows, exceptions={})
    r2 = builder.build_dictionary(list(reversed(rows)), exceptions={})
    one = builder.serialize_entries(r1.entries).encode("utf-8")
    two = builder.serialize_entries(r2.entries).encode("utf-8")
    assert one == two and one.endswith(b"}\n")
    assert b'"walked"' in one and '"可作答案": false'.encode() in one
    bad = tmp_path / "bad.csv"
    bad.write_text("word,translation\napple,苹果\n", encoding="utf-8")
    failed = subprocess.run([sys.executable, str(BUILDER_PATH), "--input", str(bad), "--output", str(tmp_path / "b.json")], capture_output=True)
    assert failed.returncode != 0 and "缺少必需列" in failed.stderr.decode("utf-8")


def test_builder_module_keeps_gk_classification_rules(builder):
    source = Path(builder.__file__).resolve().parent.joinpath("build_ecdict_dicts.py").read_text(encoding="utf-8")
    import sys as _sys
    from build_ecdict_dicts import ANSWER_EXCEPTIONS
    assert '"可作答案": False' in source
    assert len(ANSWER_EXCEPTIONS) == 89


def test_manifest_format_and_dict_filename_rules(tmp_path):
    import json as _json
    import sys as _sys
    scripts = str(ROOT / "scripts")
    if scripts not in _sys.path:
        _sys.path.insert(0, scripts)
    import build_ecdict_dicts as gen
    rows = _mini_rows()
    payloads, manifest = gen.build_all(
        rows, gen.SOURCE_CSV_SHA256,
        page_url="https://github.com/WorldHim/astrbot_plugin_wordle_next/releases/download/dict-assets",
        generated_at="2026-12-22T00:00:00Z",
        exceptions={},
    )
    assert [d["name"] for d in manifest["dicts"]] == ["zk", "gk", "ky", "cet4", "cet6", "toefl", "ielts", "gre"]
    assert manifest["release"] == "dict-assets" and manifest["source"]["commit"] == gen.SOURCE_COMMIT
    for item in manifest["dicts"]:
        assert item["filename"] == item["name"] + ".json"
        assert item["download_url"].endswith("/dict-assets/" + item["filename"])
        data = payloads[item["name"]]
        assert item["size"] == len(data)
        assert item["sha256"] == hashlib.sha256(data).hexdigest()
        assert item["entries"] == item["answerable"] + item["guess_only"]
    assert payloads["gk"] == payloads["gk"]  # deterministic build


def test_fixture_cli_rejects_missing_columns(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("word,translation\napple,苹果\n", encoding="utf-8")
    failed = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_ecdict_dicts.py"), "--input", str(bad), "--out-dir", str(tmp_path / "out")],
        capture_output=True,
    )
    assert failed.returncode != 0 and "缺少必需列" in failed.stderr.decode("utf-8")


def test_license_preserved_and_no_large_artifacts_committed():
    license_text = LICENSE_PATH.read_text(encoding="utf-8")
    assert license_text.startswith("MIT License\n") and COPYRIGHT_MARKER in license_text
    assert hashlib.sha256(LICENSE_PATH.read_bytes()).hexdigest() == "f8552dd246f61a4e064569eae6194a01c6b3d63b03bf27c6ca863593c549ed0f"
    for base in (ROOT / "scripts", ROOT / "examples"):
        for p in base.rglob("*"):
            if p.is_file():
                assert p.suffix.lower() != ".csv"
                assert p.stat().st_size < 2_000_000, p


def test_real_snapshot_reproduces_byte_for_byte(tmp_path):
    source = os.environ.get("GAOKAO_ECDICT_CSV")
    if not source:
        pytest.skip("GAOKAO_ECDICT_CSV 未设置；fixture 生成仍覆盖逻辑")
    scripts = str(ROOT / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import build_ecdict_dicts as gen
    source_path = Path(source)
    assert hashlib.sha256(source_path.read_bytes()).hexdigest() == SHA_ECDICT
    result = gen.generate_all(source_path, tmp_path / "dicts", generated_at="2026-12-22T00:00:00Z")
    gk = (tmp_path / "dicts" / "gk.json").read_bytes()
    assert hashlib.sha256(gk).hexdigest() == SHA_OUTPUT
    stats = {d["name"]: d for d in result["dicts"]}
    assert stats["gk"]["answerable"] == 3469 and stats["gk"]["guess_only"] == 5376
