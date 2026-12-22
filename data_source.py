"""Wordle 数据层：词典、校验与取词。"""

import json
import re
import sqlite3
from collections.abc import Sequence
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageFont
from pydantic import BaseModel, ConfigDict, Field, field_validator
from spellchecker import SpellChecker

from astrbot.api import logger
from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

data_dir = Path(__file__).resolve().parent / "resources"
fonts_dir = data_dir / "fonts"
words_dir = data_dir / "words"  # 内建词典打包资源
_DB_PATH = words_dir / "wordle.db"  # 内建词典落库文件


def _get_data_dir() -> Path:
    """用户插件数据根目录（自定义词典、统计、词云都落在这里）。"""
    return Path(get_astrbot_plugin_data_path()) / "wordle_data"


_CUSTOM_DIR = _get_data_dir() / "custom_dict"

_spell: SpellChecker | None = None


def _get_spell() -> SpellChecker:
    """惰性加载拼写检查词典，首次合法性校验时初始化。"""
    global _spell
    if _spell is None:
        _spell = SpellChecker()
    assert _spell is not None
    return _spell


def _init_db(conn: sqlite3.Connection) -> None:
    """内建与自定义两张词表及其长度索引（幂等建表）。"""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS words (dict_name TEXT NOT NULL, word TEXT NOT NULL, meaning TEXT, length INTEGER NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS custom_words (dict_name TEXT NOT NULL, word TEXT NOT NULL, meaning TEXT, length INTEGER NOT NULL, answerable INTEGER NOT NULL DEFAULT 1)"
    )
    if "answerable" not in {
        r["name"] for r in conn.execute("PRAGMA table_info(custom_words)")
    }:
        conn.execute(
            "ALTER TABLE custom_words ADD COLUMN answerable INTEGER NOT NULL DEFAULT 1"
        )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_dict_len ON words (dict_name, length)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_custom_dict_len ON custom_words (dict_name, length)"
    )


class CustomDictEntry(BaseModel):
    """自定义词条：中释可为字符串或多条释义，空值沿用旧版占位。"""

    model_config = ConfigDict(extra="forbid", strict=True)

    meaning: str = Field(alias="中释", default="")
    answerable: bool = Field(alias="可作答案", default=True)

    @field_validator("meaning", mode="before")
    @classmethod
    def _join_meanings(cls, value):
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
            if not value or any(not isinstance(s, str) or not s.strip() for s in value):
                raise ValueError("中释数组必须非空，且每个元素都是非空字符串")
            return "；".join(dict.fromkeys(s.strip() for s in value))
        raise ValueError("中释必须是字符串或字符串数组")


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """重复键会被 json.loads 静默覆盖，先拒绝，避免词条悄然丢失。"""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"重复的 JSON 键：{key!r}")
        result[key] = value
    return result


def _parse_custom_dict(dict_name: str, path: Path) -> list[tuple[str, str, str, int, int]]:
    """校验整份词典，全部通过才返回可写入的行。"""
    if not re.fullmatch(r"[A-Za-z0-9]+", dict_name):
        raise ValueError("文件名只能包含英文字母和数字")
    data = json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=_unique_json_object,
    )
    if not isinstance(data, dict):
        raise ValueError("顶层必须是 {单词: 词条对象} 形式的 JSON 对象")
    rows = []
    for raw_word, entry in data.items():
        if not re.fullmatch(r"[A-Za-z]+", raw_word):
            raise ValueError(f"单词 {raw_word!r} 只能由英文字母组成，不能包含短语、标点或空白")
        word = raw_word.lower()
        if not 3 <= len(word) <= 10:
            raise ValueError(f"单词 {raw_word!r} 长度须在 3~10 之间")
        if not isinstance(entry, dict):
            raise ValueError(f"单词 {raw_word!r} 的词条必须是 JSON 对象")
        validated = CustomDictEntry.model_validate(entry)
        rows.append((dict_name, word, validated.meaning, len(word), int(validated.answerable)))
    if len({row[1] for row in rows}) != len(rows):
        raise ValueError("单词归一化为小写后存在重复")
    return rows


def _sync_custom_dicts(conn: sqlite3.Connection) -> list[str]:
    """选读并整体替换自定义词库；坏文件只记录原因并跳过。"""
    _CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
    valid: dict[str, list[tuple[str, str, str, int, int]]] = {}
    reserved = {r[0] for r in conn.execute("SELECT DISTINCT dict_name FROM words")}
    for f in sorted(_CUSTOM_DIR.glob("*.json")):
        dict_name = f.stem
        try:
            if dict_name in reserved:
                raise ValueError("与内置词典同名，请使用其它文件名")
            valid[dict_name] = _parse_custom_dict(dict_name, f)
        except Exception as exc:  # 单份文件失败不能阻塞启动或其它词典
            logger.warning("Wordle 自定义词典 %s 无效，已跳过：%s", f.name, exc)
    with conn:
        conn.execute("DELETE FROM custom_words")
        for rows in valid.values():
            conn.executemany(
                "INSERT INTO custom_words (dict_name, word, meaning, length, answerable) VALUES (?,?,?,?,?)",
                rows,
            )
    return sorted(valid)


def _get_conn() -> sqlite3.Connection:
    """轻量连接：仅建库，不同步自定义词典（同步只在模块加载时执行一次）。"""
    conn = sqlite3.connect(str(_DB_PATH))
    conn.row_factory = sqlite3.Row
    _init_db(conn)
    return conn


def _get_conn_with_sync() -> sqlite3.Connection:
    """带自定义词典同步的连接；仅用于加载词典清单这类低频场景。"""
    conn = _get_conn()
    _sync_custom_dicts(conn)
    return conn


def refresh_custom_dicts() -> list[str]:
    """重新读取词典目录并替换内存缓存；插件启动或重载时调用。"""
    global _dic_list
    with _get_conn() as conn:
        _sync_custom_dicts(conn)
    _dic_list = None
    return get_dic_list()


def _get_dic_list() -> list[str]:
    """查内建与自定义表里出现过的全部词典名（去重排序）。"""
    with _get_conn_with_sync() as conn:
        rows = conn.execute(
            "SELECT DISTINCT dict_name FROM words "
            "UNION SELECT DISTINCT dict_name FROM custom_words ORDER BY dict_name"
        ).fetchall()
    return [r["dict_name"] for r in rows]


_dic_list: list[str] | None = None


def get_dic_list() -> list[str]:
    """惰性加载并缓存可用词典名，避免 import 期副作用。"""
    global _dic_list
    if _dic_list is None:
        _dic_list = _get_dic_list()
    assert _dic_list is not None
    return _dic_list


def legal_word(word: str) -> bool:
    """拼写检查器判定是否为合法英文单词。"""
    return not _get_spell().unknown((word,))


def is_valid_guess(word: str, dic_name: str | None = None) -> bool:
    """可猜英文词或本局词典中的任意词形；dic_name=None 表示全部词典。"""
    word = word.lower()
    if legal_word(word):
        return True
    with _get_conn() as conn:
        if dic_name is None:
            row = conn.execute(
                "SELECT 1 FROM words WHERE LOWER(word)=? "
                "UNION SELECT 1 FROM custom_words WHERE LOWER(word)=? LIMIT 1",
                (word, word),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT 1 FROM words WHERE dict_name=? AND LOWER(word)=? "
                "UNION SELECT 1 FROM custom_words WHERE dict_name=? AND LOWER(word)=? LIMIT 1",
                (dic_name, word, dic_name, word),
            ).fetchone()
    return row is not None


def random_word(dic_name: str = "CET4", word_length: int = 5) -> tuple[str, str]:
    """按词典+长度随机取一个单词：内建 words 表优先，未命中回退到 custom_words。"""
    with _get_conn() as conn:
        for table in ("words", "custom_words"):
            row = conn.execute(
                f"SELECT word, meaning FROM {table} WHERE dict_name = ? AND length = ? "
                + ("AND answerable = 1 " if table == "custom_words" else "")
                + "ORDER BY RANDOM() LIMIT 1",
                (dic_name, word_length),
            ).fetchone()
            if row:
                return row["word"], row["meaning"]
    raise ValueError(f"词典 {dic_name} 中不存在长度为 {word_length} 的单词")


def save_png(img: Image.Image) -> BytesIO:
    """PIL 图像转 RGBA PNG 字节流。"""
    img = img.convert("RGBA")
    output = BytesIO()
    img.save(output, format="png")
    output.seek(0)
    return output


def words_of_length(
    dic_name: str | None = None, word_length: int = 5
) -> list[str]:
    """Absurdle 候选词池：合并全部词典（或仅指定词典）中该长度的单词，按小写去重。"""
    with _get_conn() as conn:
        if dic_name is None:
            rows = conn.execute(
                "SELECT DISTINCT LOWER(word) FROM words WHERE length=? "
                "UNION SELECT DISTINCT LOWER(word) FROM custom_words WHERE length=? AND answerable=1",
                (word_length, word_length),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT DISTINCT LOWER(word) FROM words WHERE dict_name=? AND length=? "
                "UNION SELECT DISTINCT LOWER(word) FROM custom_words WHERE dict_name=? AND length=? AND answerable=1",
                (dic_name, word_length, dic_name, word_length),
            ).fetchall()
    return sorted(r[0] for r in rows)


def meaning_of(word: str) -> str:
    """跨表取第一个非空释义，供 Absurdle 获胜/结束揭晓。"""
    with _get_conn() as conn:
        for table in ("words", "custom_words"):
            answerable_clause = "AND answerable=1 " if table == "custom_words" else ""
            row = conn.execute(
                f"SELECT meaning FROM {table} WHERE LOWER(word)=? "
                f"AND meaning IS NOT NULL AND meaning!='' {answerable_clause} LIMIT 1",
                (word.lower(),),
            ).fetchone()
            if row:
                return row["meaning"]
    return ""


def random_word_all(min_len: int = 3, max_len: int = 8) -> tuple[str, str]:
    """从所有词典随机选一个长度在 [min_len, max_len] 的单词（跨词典小写去重抽样）。"""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT word, meaning FROM ("
            "SELECT word, meaning FROM words WHERE length BETWEEN ? AND ? "
            "UNION ALL "
            "SELECT word, meaning FROM custom_words WHERE length BETWEEN ? AND ? AND answerable=1"
            ") GROUP BY LOWER(word) ORDER BY RANDOM() LIMIT 1",
            (min_len, max_len, min_len, max_len),
        ).fetchone()
    if row is None:
        raise ValueError(f"所有词典中不存在长度为 {min_len}-{max_len} 的单词")
    return row["word"], row["meaning"]


def load_font(name: str, size: int) -> ImageFont.FreeTypeFont:
    """从打包字体目录加载 TTF 字体。"""
    font_path = fonts_dir / name
    return ImageFont.truetype(str(font_path), size, encoding="utf-8")
