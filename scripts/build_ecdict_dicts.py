#!/usr/bin/env python3
"""从 ECDICT 考试标签批量生成 Wordle 外置词典（仅标准库，不联网）。

在子进程下载并校验固定 ECDICT 快照后，一次生成 8 份词典与 manifest::

    python scripts/build_ecdict_dicts.py --input ecdict.csv --out-dir dist/dicts

产物是 ``{"word": {"中释": ...}}``，只用于猜测的规则变形额外带
``"可作答案": false``。分类依据 ECDICT 的 exchange 词元关系和标准英文
拼写规则：原形、独立词义和不规则变形保留为答案；规则变形默认只作猜测。
没有有效中文义项的记录不进入答案，也不进入产物。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

SOURCE_COMMIT = "39cfb9672c0906b63569e0453c2e6abfb9ab182a"
SOURCE_CSV_URL = (
    "https://raw.githubusercontent.com/skywind3000/ECDICT/"
    f"{SOURCE_COMMIT}/ecdict.csv"
)
SOURCE_CSV_SHA256 = "d1ecbdf9ee2b920afb6f430ca6b6bb9f559588cf0dff86e04bd255f9390843cc"
SOURCE_LICENSE_SHA256 = "f8552dd246f61a4e064569eae6194a01c6b3d63b03bf27c6ca863593c549ed0f"

MIN_LENGTH = 3
MAX_LENGTH = 10
WORD_RE = re.compile(r"[a-z]{%d,%d}" % (MIN_LENGTH, MAX_LENGTH))
ANY_WORD_RE = re.compile(r"[a-z]+")
CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
LINE_BREAK_RE = re.compile(r"\\r\\n|\\n|\\r|\r\n|\r|\n")
FORWARD_KEYS = ("p", "d", "i", "3", "s", "r", "t")
VOWELS = "aeiou"
REQUIRED_FIELDS = ("word", "translation", "exchange", "tag")

# 外置词典名称与 ECDICT tag 的固定映射；顺序即 manifest 展示顺序。
DICTIONARY_SPECS: tuple[tuple[str, str, str], ...] = (
    ("zk", "zk", "中考核心词汇（ECDICT zk 标签）"),
    ("gk", "gk", "高考词汇（ECDICT gk 标签）"),
    ("ky", "ky", "考研词汇（ECDICT ky 标签）"),
    ("cet4", "cet4", "大学英语四级（ECDICT cet4 标签）"),
    ("cet6", "cet6", "大学英语六级（ECDICT cet6 标签）"),
    ("toefl", "toefl", "托福词汇（ECDICT toefl 标签）"),
    ("ielts", "ielts", "雅思词汇（ECDICT ielts 标签）"),
    ("gre", "gre", "GRE 词汇（ECDICT gre 标签）"),
)

# 8 份词典共用的分类表条数；gk 的 89 条例外在其它标签下也有独立释义词
# 不存在规则分类时会被过滤，表内未出现的词不报错（按标签单独判断）。


# 这里收录的是“拼写符合规则变形，但本身已有独立常用词义”的 gk 词。
# 只有上表这些词因为独立词义而不降级为仅猜测形；每条说明分别是它被
# 保留的理由。其余规则匹配的变形默认只作猜测；不规则变形直接保留答案，
# 不需要在此登记。每条都经 ECDICT 的中释人工复核。
ANSWER_EXCEPTIONS = {
    "accustomed": "a. 惯常的、习惯了的（形容词）",
    "addicted": "a. 沉溺于…的（形容词）",
    "amazing": "a. 令人惊异的（形容词）",
    "bedclothes": "n. 铺盖、床上用品（独立复数名词）",
    "beginning": "n. 开始（独立名词）",
    "being": "n. 存在、生命、生物（独立名词）",
    "boating": "n. 划船（独立名词）",
    "bored": "a. 无聊的、烦人的（形容词）",
    "boring": "a. 烦人的、无聊的（形容词）",
    "bowling": "n. 保龄球（独立名词）",
    "boxing": "n. 拳击（独立名词）",
    "building": "n. 建筑物（独立名词）",
    "cheers": "interj. 干杯、再见（感叹词）",
    "chips": "n. 炸土豆条、筹码（独立复数名词义）",
    "chopsticks": "n. 筷子（日常独立名词，通常用复数）",
    "cleaner": "n. 清洁工、清洁剂（独立名词）",
    "clothes": "n. 衣服（独立复数名词）",
    "crossing": "n. 横越、渡口、交叉点（独立名词）",
    "crowded": "a. 拥挤的、塞满的（形容词）",
    "customs": "n. 海关、关税（独立复数名词义）",
    "delighted": "a. 高兴的（形容词）",
    "disabled": "a. 有缺陷的、残废的（形容词）",
    "disgusting": "a. 令人厌恶的（形容词）",
    "disturbing": "a. 令人不安的（形容词）",
    "does": "do 的第三人称单数；高频功能词，保留答案",
    "drawing": "n. 图画、制图（独立名词）",
    "drier": "n. 干燥机、干燥剂（独立名词）",
    "ending": "n. 终止、收场（独立名词）",
    "evening": "n. 傍晚、晚间（独立名词）",
    "feed": "n. 饲料；vt. 喂、饲养（独立名词和动词）",
    "feeling": "n. 感觉、情绪；a. 有同情心的",
    "flaming": "a. 燃烧的、热烈的（形容词）",
    "following": "n. 部下、追随者；a. 下列的（独立词义）",
    "founding": "n. 铸造（独立名词义）",
    "freezing": "a. 冰冻的、严寒的（形容词）",
    "fried": "a. 油炸的（形容词）",
    "furnished": "a. 有家具的（形容词）",
    "gardening": "n. 园艺（独立名词）",
    "gifted": "a. 有天才的（形容词）",
    "greeting": "n. 问候、祝贺（独立名词）",
    "hearing": "n. 听觉、听讯（独立名词）",
    "later": "adv. 以后、随后（独立副词）",
    "latest": "a. 最近的、最新的（独立形容词）",
    "leading": "a. 领导的、主要的；n. 领导（独立词义）",
    "learned": "a. 有学问的、学术上的（形容词）",
    "living": "n. 生活、生计；a. 活着的（独立词义）",
    "married": "a. 已婚的（形容词）",
    "meaning": "n. 意义、含义（独立名词）",
    "means": "n. 方法、手段、财产（独立名词义）",
    "meeting": "n. 会议、会面（独立名词）",
    "number": "n. 数、数字；vt. 计算（独立名词和动词）",
    "nursing": "n. 看护、护理（独立名词）",
    "opening": "n. 开始、口子；a. 开始的（独立词义）",
    "outgoing": "a. 外向的、即将离职的（形容词）",
    "outing": "n. 郊游、远足（独立名词）",
    "painting": "n. 画、绘画、油漆（独立名词）",
    "parking": "n. 停车（独立名词）",
    "pleased": "a. 高兴的、满意的（形容词）",
    "printing": "n. 印刷、印刷术（独立名词）",
    "puzzled": "a. 困惑的（形容词）",
    "reading": "n. 阅读、读物（独立名词）",
    "regards": "n. 问候、致意（独立复数名词义）",
    "repairs": "n. 备件、修理费、修理工作（独立复数名词义）",
    "running": "n. 赛跑、运转；a. 流动的（独立词义）",
    "sailing": "n. 航行、航海术（独立名词）",
    "saying": "n. 谚语、言论（独立名词）",
    "scissors": "n. 剪刀（通常用复数的独立名词）",
    "scores": "n. 大量、众多、得分（独立复数名词义）",
    "shooting": "n. 射击、发射、猎场（独立名词）",
    "shopping": "n. 购物（独立名词）",
    "shorts": "n. 短裤（独立复数名词）",
    "smoking": "n. 吸烟（独立名词）",
    "spelling": "n. 拼写、拼法（独立名词）",
    "stocking": "n. 长袜（独立名词）",
    "stranger": "n. 陌生人（独立名词）",
    "suffering": "n. 苦难、受苦（独立名词）",
    "sunglasses": "n. 太阳镜（独立复数名词）",
    "swimming": "n. 游泳（独立名词）",
    "thinking": "n. 思考、思想（独立名词）",
    "tired": "a. 疲累的、厌倦的（形容词）",
    "training": "n. 训练、培养（独立名词）",
    "warning": "n. 警告、预兆（独立名词）",
    "wedding": "n. 婚礼（独立名词）",
    "weed": "n. 杂草；v. 除草（独立名词和动词）",
    "willing": "a. 乐意的、自愿的（形容词）",
    "works": "n. 工厂、著作（独立复数名词义）",
    "worried": "a. 担心的（形容词）",
    "wounded": "a. 受伤的（形容词）",
    "writing": "n. 书写、著作（独立名词）",
}


@dataclass
class BuildResult:
    entries: dict
    stats: dict = field(default_factory=dict)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_word(raw: str) -> tuple[str | None, str | None]:
    """规范小写：小写或 Titlecase 保留，全大写/混合大小写及含标点者排除。"""
    word = (raw or "").strip()
    if not word:
        return None, "empty"
    if not word.isascii():
        return None, "non_ascii"
    if not word.isalpha():
        return None, "non_alpha_or_phrase"
    if word.islower():
        return word.lower(), None
    if len(word) > 1 and word[0].isupper() and word[1:].islower():
        return word.lower(), None
    return None, "all_caps_or_mixed_case"


def split_translation(raw: str) -> tuple[list[str], int]:
    lines: list[str] = []
    invalid = 0
    for piece in LINE_BREAK_RE.split(raw or ""):
        line = piece.strip()
        if not line:
            continue
        if not CJK_RE.search(line):
            invalid += 1
            continue
        lines.append(line)
    return lines, invalid


def parse_exchange(raw: str) -> dict[str, list[str]]:
    parsed: dict[str, list[str]] = {}
    for item in (raw or "").split("/"):
        if ":" not in item:
            continue
        key, value = item.split(":", 1)
        key, value = key.strip(), value.strip()
        if key and value:
            parsed.setdefault(key, []).append(value)
    return parsed


def lower_values(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        lowered = (value or "").strip().lower()
        if lowered and lowered not in result:
            result.append(lowered)
    return result


def _merge_record(store: dict[str, dict], word: str, row: dict) -> tuple[list[str], int]:
    lines, invalid = split_translation(row.get("translation") or "")
    exchange = {k: lower_values(v) for k, v in parse_exchange(row.get("exchange") or "").items()}
    exchange = {k: v for k, v in exchange.items() if v}
    rec = store.setdefault(word, {"lines": [], "exchange": defaultdict(list)})
    added = 0
    for line in dict.fromkeys(lines):
        if line not in rec["lines"]:
            rec["lines"].append(line)
            added += 1
    for key, values in exchange.items():
        bucket = rec["exchange"][key]
        for value in values:
            if value not in bucket:
                bucket.append(value)
    return lines, invalid


# ---- 标准拼写规则：只描述规则变形，不规则变化不匹配这些模式 ----
def _cvc(lemma: str) -> bool:
    return (
        len(lemma) >= 3
        and lemma[-1] not in VOWELS + "wxy"
        and lemma[-2] in VOWELS
        and lemma[-3] not in VOWELS
    )


def plural_or_third(lemma: str) -> set[str]:
    if lemma.endswith(("s", "x", "z", "ch", "sh")):
        return {lemma + "es"}
    if lemma.endswith("o"):
        return {lemma + "es", lemma + "s"}
    if lemma.endswith("y") and len(lemma) > 1 and lemma[-2] not in VOWELS:
        return {lemma[:-1] + "ies"}
    return {lemma + "s"}


def past_or_participle(lemma: str) -> set[str]:
    if lemma.endswith("e"):
        return {lemma + "d"}
    if lemma.endswith("y") and len(lemma) > 1 and lemma[-2] not in VOWELS:
        return {lemma[:-1] + "ied"}
    forms = {lemma + "ed"}
    if _cvc(lemma):
        forms.add(lemma + lemma[-1] + "ed")
    return forms


def present_participle(lemma: str) -> set[str]:
    if lemma == "be":
        return {"being"}
    if lemma.endswith("ie"):
        forms = {lemma[:-2] + "ying"}
    elif lemma.endswith("e") and not lemma.endswith(("ee", "oe", "ye")):
        forms = {lemma[:-1] + "ing"}
    else:
        forms = {lemma + "ing"}
    if lemma in {"age", "dye", "eye", "singe", "hoe", "shoe", "toe", "cue", "queue"}:
        forms.add(lemma + "ing")
    if _cvc(lemma):
        forms.add(lemma + lemma[-1] + "ing")
    return forms


def degree_form(lemma: str, suffix: str) -> set[str]:
    if lemma.endswith("e"):
        forms = {lemma[:-1] + suffix}
    elif lemma.endswith("y") and len(lemma) > 1 and lemma[-2] not in VOWELS:
        forms = {lemma[:-1] + "i" + suffix}
    else:
        forms = {lemma + suffix}
    if _cvc(lemma):
        forms.add(lemma + lemma[-1] + suffix)
    return forms


def regular_forms(lemma: str, key: str) -> set[str]:
    if key in ("s", "3"):
        return plural_or_third(lemma)
    if key in ("p", "d"):
        return past_or_participle(lemma)
    if key == "i":
        return present_participle(lemma)
    if key == "r":
        return degree_form(lemma, "er")
    if key == "t":
        return degree_form(lemma, "est")
    return set()


def _valid_meaning(lines: list[str]) -> str | list[str] | None:
    if not lines:
        return None
    return lines[0] if len(lines) == 1 else list(lines)


def _inflection_note(lemma: str, keys: Iterable[str]) -> str:
    kinds = set(keys)
    normalized = "".join(sorted(kinds))
    if normalized == "dp":
        suffix = "过去式和过去分词"
    elif normalized == "p":
        suffix = "过去式"
    elif normalized == "d":
        suffix = "过去分词"
    elif normalized == "i":
        suffix = "现在分词"
    elif normalized == "3":
        suffix = "第三人称单数"
    elif normalized == "s":
        suffix = "复数"
    elif normalized == "r":
        suffix = "比较级"
    elif normalized == "t":
        suffix = "最高级"
    elif normalized == "3s":
        suffix = "第三人称单数和复数"
    else:
        suffix = "词形变化（" + "、".join(kinds) + "）"
    return f"{lemma} 的{suffix}"


def _relations_for(
    word: str,
    forward_index: dict[str, dict[str, set[str]]],
    gk: dict[str, dict],
) -> dict[str, set[str]]:
    """返回 word 的词元→变换类型；同时看正向 exchange 与该词自己的 0:。"""
    rel: dict[str, set[str]] = defaultdict(set)
    for lemma, keys in forward_index.get(word, {}).items():
        rel[lemma].update(keys)
    g = gk[word]
    for lemma in g["exchange"].get("0", []):
        if lemma == word:
            continue
        kinds = g["exchange"].get("1", [])
        for kind in kinds or ["?"]:
            for char in kind:
                rel[lemma].add(char)
        if not kinds:
            rel[lemma].add("?")
    return dict(rel)


def build_dictionary(
    rows: Iterable[dict],
    source_csv_sha256: str = "",
    *,
    tag: str = "gk",
    exceptions: dict[str, str] | None = None,
) -> BuildResult:
    """Build one ECDICT-tag dictionary.

    ``tag`` selects the ECDICT tag (zk/gk/ky/cet4/cet6/toefl/ielts/gre).
    ``exceptions`` defaults to the reviewed ANSWER_EXCEPTIONS table for gk;
    for other tags only matching entries are kept during classification.
    """
    tag = normalize_tag(tag)
    supplied_exceptions = exceptions is not None
    exception_table = ANSWER_EXCEPTIONS if exceptions is None else exceptions
    rows_total = 0
    gk_rows = 0
    invalid_lines_dropped = 0
    excluded: Counter = Counter()
    outside_length: Counter = Counter()
    records: dict[str, dict] = {}
    gk_all: dict[str, dict] = {}
    gk_answer_rows: set[str] = set()
    gk_in_scope: dict[str, dict] = {}
    all_tags = {name for name, _, _ in DICTIONARY_SPECS}
    for row in rows:
        rows_total += 1
        raw_word = row.get("word") or ""
        normalized, reason = normalize_word(raw_word)
        tags = set((row.get("tag") or "").split())
        # 全量行只用于 3~10 位词形/词元的 exchange 互证，以及目标标签词元（含
        # 过短、过长者）自己的 exchange；长非目标行无需建立对象。
        if normalized is not None and (
            WORD_RE.fullmatch(normalized) or (tags & all_tags and ANY_WORD_RE.fullmatch(normalized))
        ):
            _lines, invalid = _merge_record(records, normalized, row)
            if tag in tags:
                invalid_lines_dropped += invalid
        if tag not in tags:
            continue
        gk_rows += 1
        if reason is not None:
            excluded[reason] += 1
            continue
        assert normalized is not None
        g = gk_all.setdefault(normalized, {"lines": [], "exchange": defaultdict(list)})
        _lines, _ = _merge_record({normalized: g}, normalized, row)
        if not g["lines"]:
            excluded["no_valid_chinese_meaning"] += 1
        if len(normalized) < MIN_LENGTH:
            outside_length["too_short"] += 1
        elif len(normalized) > MAX_LENGTH:
            outside_length["too_long"] += 1
        else:
            if g["lines"]:
                gk_answer_rows.add(normalized)
                gk_in_scope[normalized] = g

    forward_index: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for lemma, rec in records.items():
        for key in FORWARD_KEYS:
            for form in rec["exchange"].get(key, []):
                if form != lemma and WORD_RE.fullmatch(form):
                    forward_index[form][lemma].add(key)

    # 分类关系相关的 gk 词。记录字典里只保留至少有一条中文释义的 gk 词。
    relation_map: dict[str, dict[str, set[str]]] = {}
    irregular_answers: set[str] = set()
    regular_candidates: set[str] = set()
    for word in sorted(gk_in_scope):
        rel = _relations_for(word, forward_index, gk_in_scope)
        if not rel:
            continue
        relation_map[word] = rel
        # 任一真实规则关系成立即视为规则匹配；ECDICT 偶有错误的反向标签
        # （例如把 feeling 也标成 felt 的现在分词），不能因此把正确关系丢掉。
        is_regular = any(
            key in FORWARD_KEYS and word in regular_forms(lemma, key)
            for lemma, keys in rel.items()
            for key in keys
        )
        (regular_candidates if is_regular else irregular_answers).add(word)

    if supplied_exceptions:
        missing_exceptions = set(exception_table) - regular_candidates
        if missing_exceptions:
            raise ValueError(f"人工例外表含非规则变形或非 {tag} 词条: {sorted(missing_exceptions)}")
        effective_exceptions = exception_table
    else:
        # 未显式传表时沿用人工复核的独立词义表，只对当前标签中真正出现的规则变形生效；
        # gk 保留全表强校验避免例外登记退化。
        if tag == "gk":
            missing_exceptions = set(exception_table) - regular_candidates
            if missing_exceptions:
                raise ValueError(f"人工例外表含非规则变形或非 {tag} 词条: {sorted(missing_exceptions)}")
        effective_exceptions = {w: r for w, r in exception_table.items() if w in regular_candidates}
    kept_exceptions = regular_candidates & set(effective_exceptions)
    regular_guess_candidates = regular_candidates - kept_exceptions

    base_answers = set(gk_in_scope) - set(relation_map)
    answers = base_answers | irregular_answers | kept_exceptions

    # 规则词形只从 gk 词元出发（含因过短或过长而未能入答案池的 gk 词元）。
    # 若某条 gk 规则变形的原形本身不在 gk 名单里（如 souvenirs/souvenir），
    # 则额外允许该原形作词元，避免收词不全。其余非 gk 词汇不扩建词表。
    lemma_sources = set(gk_all) - regular_guess_candidates
    for form in regular_guess_candidates:
        lemma_sources.update(forward_index.get(form, {}))
    lemma_sources -= regular_guess_candidates
    derived_relations: dict[str, set[tuple[str, str]]] = defaultdict(set)
    rejected: Counter = Counter()
    for lemma in sorted(lemma_sources):
        rec = records.get(lemma)
        if rec is None or not rec["lines"]:
            continue
        for key in FORWARD_KEYS:
            for form in rec["exchange"].get(key, []):
                if form == lemma or not WORD_RE.fullmatch(form):
                    continue
                if form not in records or not records[form]["lines"]:
                    rejected["form_not_in_ecdict"] += 1
                    continue
                if form not in regular_forms(lemma, key):
                    rejected["irregular_or_unknown_variant"] += 1
                    continue
                if form in answers:
                    rejected["already_answer"] += 1
                    continue
                back = set(records[form]["exchange"].get("0", []))
                if lemma not in back:
                    rejected["no_reciprocal_lemma"] += 1
                    continue
                derived_relations[form].add((lemma, key))

    entries: dict[str, dict] = {}
    for word in sorted(answers):
        entries[word] = {"中释": _valid_meaning(gk_in_scope[word]["lines"])}
    guess_only: dict[str, dict] = {}
    for word in sorted(derived_relations):
        if word in entries:
            continue
        notes: list[str] = []
        by_lemma: dict[str, set[str]] = defaultdict(set)
        for lemma, key in sorted(derived_relations[word]):
            by_lemma[lemma].add(key)
        for lemma in sorted(by_lemma):
            note = _inflection_note(lemma, by_lemma[lemma])
            if note not in notes:
                notes.append(note)
        guess_only[word] = {"中释": notes[0] if len(notes) == 1 else notes, "可作答案": False}
    entries.update(guess_only)
    entries = {word: entries[word] for word in sorted(entries)}

    def length_dist(words: Iterable[str]) -> dict[str, int]:
        counts = Counter(len(w) for w in words)
        return {str(n): counts.get(n, 0) for n in range(MIN_LENGTH, MAX_LENGTH + 1)}

    if tag == "gk":
        assert regular_guess_candidates <= set(guess_only), "gk 仅猜测候选必须被规则派生收录"
    stats = {
        "tag": tag,
        "source_commit": SOURCE_COMMIT,
        "source_csv_url": SOURCE_CSV_URL,
        "source_csv_sha256": source_csv_sha256,
        "expected_source_csv_sha256": SOURCE_CSV_SHA256,
        "source_csv_sha256_matches_reference": (
            source_csv_sha256 == SOURCE_CSV_SHA256 if source_csv_sha256 else None
        ),
        "rows_total": rows_total,
        "gk_rows": gk_rows,
        "gk_rows_excluded_by_shape_or_meaning": json.dumps(dict(sorted(excluded.items())), ensure_ascii=False, sort_keys=True),
        "gk_rows_outside_answer_length": json.dumps(dict(sorted(outside_length.items())), ensure_ascii=False),
        "gk_words_grouped_after_dedupe": len(gk_all),
        "gk_entries_in_scope_with_chinese_meaning": len(gk_answer_rows),
        "gk_entries_with_inflection_relations": len(relation_map),
        "base_form_answers": len(base_answers),
        "irregular_inflections_kept_as_answers": len(irregular_answers),
        "irregular_answers": sorted(irregular_answers),
        "regular_inflection_candidates": len(regular_candidates),
        "regular_exceptions_kept_as_answers": len(kept_exceptions),
        "regular_exception_reasons": {w: effective_exceptions[w] for w in sorted(kept_exceptions)},
        "regular_gk_candidates_guess_only": sorted(regular_guess_candidates),
        "answer_count": len(answers),
        "guess_only_count": len(guess_only),
        "guess_only_from_regular_derivations": len(derived_relations),
        "total_keys": len(entries),
        "answer_length_distribution": json.dumps(length_dist(answers), ensure_ascii=False, sort_keys=True),
        "guess_only_length_distribution": json.dumps(length_dist(guess_only), ensure_ascii=False, sort_keys=True),
        "total_length_distribution": json.dumps(length_dist(entries), ensure_ascii=False, sort_keys=True),
        "derivation_rejections": json.dumps(dict(sorted(rejected.items())), ensure_ascii=False, sort_keys=True),
        "gk_invalid_meaning_lines_dropped": invalid_lines_dropped,
        "entries": entries,
    }
    return BuildResult(entries=entries, stats=stats)


def normalize_tag(tag: str) -> str:
    """归一化 ECDICT 标签名；未知标签给出可读错误。"""
    value = str(tag).strip().lower()
    if value not in {name for name, _, _ in DICTIONARY_SPECS}:
        raise ValueError(f"不支持的 ECDICT 标签：{tag!r}（可选：{', '.join(name for name, _, _ in DICTIONARY_SPECS)}）")
    return value


def load_csv_rows(input_path: Path) -> list[dict]:
    with input_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fields = reader.fieldnames or []
        missing = [f for f in REQUIRED_FIELDS if f not in fields]
        if missing:
            raise ValueError(f"输入 CSV 缺少必需列: {missing}；实际列: {fields}")
        return list(reader)


def serialize_entries(entries: dict) -> str:
    return json.dumps(entries, ensure_ascii=False, indent=2) + "\n"


def serialize_entries(entries: dict) -> str:
    return json.dumps(entries, ensure_ascii=False, indent=2) + "\n"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _dict_url(name: str, page_url: str) -> str:
    return f"{page_url.rstrip('/')}/{name}.json"


def build_all(
    rows: list[dict],
    source_csv_sha256: str,
    *,
    page_url: str,
    generated_at: str,
    exceptions: dict[str, str] | None = None,
) -> tuple[dict[str, bytes], dict]:
    """生成 8 份词典与 manifest；返回 (name->bytes, manifest)。"""
    payloads: dict[str, bytes] = {}
    dict_items: list[dict] = []
    for name, tag, title in DICTIONARY_SPECS:
        result = build_dictionary(
            rows, source_csv_sha256, tag=tag,
            **({"exceptions": exceptions} if exceptions is not None else {}),
        )
        payload = serialize_entries(result.entries).encode("utf-8")
        payloads[name] = payload
        answers = sum(1 for entry in result.entries.values() if entry.get("可作答案") is not False)
        guesses = len(result.entries) - answers
        dict_items.append(
            {
                "name": name,
                "title": title,
                "filename": f"{name}.json",
                "entries": len(result.entries),
                "answerable": answers,
                "guess_only": guesses,
                "size": len(payload),
                "sha256": sha256_bytes(payload),
                "download_url": _dict_url(name, page_url),
            }
        )
    manifest = {
        "schema_version": 1,
        "release": "dict-assets",
        "generated_at": generated_at,
        "source": {
            "name": "ECDICT",
            "commit": SOURCE_COMMIT,
            "csv_url": SOURCE_CSV_URL,
            "csv_sha256": SOURCE_CSV_SHA256,
            "license": "MIT",
            "license_sha256": SOURCE_LICENSE_SHA256,
        },
        "dicts": dict_items,
    }
    return payloads, manifest


def generate_all(
    input_path: Path,
    out_dir: Path,
    *,
    page_url: str = "https://github.com/WorldHim/astrbot_plugin_wordle_next/releases/download/dict-assets",
    generated_at: str | None = None,
) -> dict:
    rows = load_csv_rows(input_path)
    source_sha = sha256_file(input_path)
    if generated_at is None:
        generated_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payloads, manifest = build_all(rows, source_sha, page_url=page_url, generated_at=generated_at)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, payload in payloads.items():
        (out_dir / f"{name}.json").write_bytes(payload)
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    (out_dir / "manifest.json").write_bytes(manifest_bytes)
    return {
        "manifest": str(out_dir / "manifest.json"),
        "manifest_sha256": sha256_bytes(manifest_bytes),
        "source_csv_sha256": source_sha,
        "source_csv_sha256_matches_reference": source_sha == SOURCE_CSV_SHA256,
        "dicts": manifest["dicts"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="从 ECDICT 标签批量生成 8 份 Wordle 外置词典与 manifest（仅标准库）。")
    parser.add_argument("-i", "--input", required=True, type=Path, help="ECDICT ecdict.csv 路径（UTF-8）")
    parser.add_argument("-o", "--out-dir", type=Path, required=True, help="输出目录（写入 zk/gk/ky/cet4/cet6/toefl/ielts/gre.json 与 manifest.json）")
    parser.add_argument("--page-url", default="https://github.com/WorldHim/astrbot_plugin_wordle_next/releases/download/dict-assets", help="manifest 中附件下载前缀")
    parser.add_argument("--generated-at", default=None, help="manifest generated_at（UTC ISO8601；默认当前时间）")
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    try:
        result = generate_all(args.input, args.out_dir, page_url=args.page_url, generated_at=args.generated_at)
    except (OSError, ValueError, csv.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if result["source_csv_sha256_matches_reference"] is False:
        print("warning: 输入 CSV 的 sha256 与参考快照不一致，统计/内容可能不同。", file=sys.stderr)
    for item in result["dicts"]:
        print(f"{item['name']}: entries={item['entries']} answerable={item['answerable']} guess_only={item['guess_only']} size={item['size']} sha256={item['sha256']}")
    print(f"manifest: {result['manifest']} sha256={result['manifest_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
