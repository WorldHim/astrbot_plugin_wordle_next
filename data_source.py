"""Wordle 数据层：词典、校验与取词。"""

import json
import re
import os
import sqlite3
import tempfile
import threading
from collections.abc import Iterable, Sequence
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageFont
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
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


class DictionaryValidationError(ValueError):
    """自定义词典无法通过格式或内容校验；消息可安全展示给用户。"""


# 上传入口只接受有限的 JSON 文本，避免把任意大文件解入内存。
MAX_UPLOAD_BYTES = 2 * 1024 * 1024


def validate_custom_dict_name(dict_name: str, *, reserved: set[str] | None = None) -> str:
    """词典名由文件名 stem 得出；只允许 ASCII 字母数字且不与内置词典重名。"""
    if not isinstance(dict_name, str) or not re.fullmatch(r"[A-Za-z0-9]+", dict_name):
        raise DictionaryValidationError("文件名只能包含英文字母和数字，扩展名须为 .json")
    if reserved is None:
        with _get_conn() as conn:
            reserved = {r[0] for r in conn.execute("SELECT DISTINCT dict_name FROM words")}
    if dict_name.casefold() in {name.casefold() for name in reserved}:
        raise DictionaryValidationError("与内置词典同名，请使用其它文件名")
    return dict_name


def parse_custom_dict_bytes(dict_name: str, raw: bytes) -> list[tuple[str, str, str, int, int]]:
    """先做全部校验，再返回可入库的词条；不向磁盘写任何草稿。"""
    validate_custom_dict_name(dict_name)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DictionaryValidationError("文件必须是 UTF-8 编码的 JSON") from exc
    # 旧文件有 BOM 兼容；上传不强制用户用无 BOM 工具保存。
    if text.startswith("\ufeff"):
        text = text[1:]
    try:
        data = json.loads(text, object_pairs_hook=_unique_json_object)
    except (json.JSONDecodeError, ValueError) as exc:
        raise DictionaryValidationError(f"JSON 语法错误：{exc}") from exc
    if not isinstance(data, dict):
        raise DictionaryValidationError("顶层必须是 {单词: 词条对象} 形式的 JSON 对象")
    if not data:
        raise DictionaryValidationError("词典不能为空，至少需要一条词条")
    rows = []
    for raw_word, entry in data.items():
        if not isinstance(raw_word, str) or not re.fullmatch(r"[A-Za-z]+", raw_word):
            raise DictionaryValidationError(
                f"单词 {raw_word!r} 只能由英文字母组成，不能包含短语、标点或空白"
            )
        word = raw_word.lower()
        if not 3 <= len(word) <= 10:
            raise DictionaryValidationError(f"单词 {raw_word!r} 长度须在 3~10 之间")
        if not isinstance(entry, dict):
            raise DictionaryValidationError(f"单词 {raw_word!r} 的词条必须是 JSON 对象")
        try:
            validated = CustomDictEntry.model_validate(entry)
        except ValidationError as exc:
            raise DictionaryValidationError(f"单词 {raw_word!r} 的词条无效：{exc.errors()[0].get('msg', str(exc))}") from exc
        rows.append((dict_name, word, validated.meaning, len(word), int(validated.answerable)))
    if len({row[1] for row in rows}) != len(rows):
        raise DictionaryValidationError("单词归一化为小写后存在重复")
    return rows


def _parse_custom_dict(dict_name: str, path: Path) -> list[tuple[str, str, str, int, int]]:
    """校验磁盘文件；超大文件直接拒绝，和上传入口保持同一套规则。"""
    try:
        size = path.stat().st_size
        if size > MAX_UPLOAD_BYTES:
            raise DictionaryValidationError(f"文件超过 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB 上限")
        return parse_custom_dict_bytes(dict_name, path.read_bytes())
    except OSError as exc:
        raise DictionaryValidationError(f"无法读取文件：{exc}") from exc
    except DictionaryValidationError:
        raise


def _sync_custom_dicts(conn: sqlite3.Connection) -> list[str]:
    """选读并整体替换自定义词库；坏文件只记录原因并跳过。"""
    _CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
    valid: dict[str, list[tuple[str, str, str, int, int]]] = {}
    reserved = {r[0].casefold() for r in conn.execute("SELECT DISTINCT dict_name FROM words")}
    for f in sorted(_CUSTOM_DIR.glob("*.json")):
        dict_name = f.stem
        try:
            if dict_name.casefold() in reserved:
                raise DictionaryValidationError("与内置词典同名，请使用其它文件名")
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


_CUSTOM_LOCK = threading.RLock()


def refresh_custom_dicts() -> list[str]:
    """重新读取词典目录并整体替换缓存；插件启动、重载和上传成功后调用。"""
    global _dic_list
    with _CUSTOM_LOCK:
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
    """惰性加载并缓存可用词典名，避免 import 期副作用；与上传刷新串行。"""
    global _dic_list
    with _CUSTOM_LOCK:
        if _dic_list is None:
            _dic_list = _get_dic_list()
        assert _dic_list is not None
        return _dic_list


def custom_dict_filename(filename: str) -> str:
    """上传文件名只允许单层 <英文字母数字>.json，不取客户端路径。"""
    if not isinstance(filename, str):
        raise DictionaryValidationError("缺少词典文件名")
    m = re.fullmatch(r"([A-Za-z0-9]+)\.json", filename, re.IGNORECASE)
    if not m:
        raise DictionaryValidationError("文件名须为字母或数字命名，例如 school.json（不能含路径、空格或其它扩展名）")
    return m.group(1)


def get_dictionary_catalog() -> list[dict]:
    """供 WebUI 展示的已加载词典清单（有效文件 + 内置词典），不含路径。"""
    catalog: list[dict] = []
    with _get_conn() as conn:
        builtins = conn.execute(
            "SELECT dict_name, COUNT(*) AS entries FROM words GROUP BY dict_name ORDER BY dict_name"
        ).fetchall()
        custom = conn.execute(
            "SELECT dict_name, COUNT(*) AS entries, SUM(CASE WHEN answerable = 1 THEN 1 ELSE 0 END) AS answers "
            "FROM custom_words GROUP BY dict_name ORDER BY dict_name"
        ).fetchall()
    for row in builtins:
        catalog.append({
            "name": row["dict_name"], "builtin": True, "entries": row["entries"],
            "answerable": row["entries"], "guess_only": 0,
        })
    for row in custom:
        entries = row["entries"]
        answers = int(row["answers"] or 0)
        catalog.append({
            "name": row["dict_name"], "builtin": False, "entries": entries,
            "answerable": answers, "guess_only": entries - answers,
        })
    return catalog


def save_custom_dict(filename: str, raw: bytes) -> dict:
    """校验上传字节，原子保存到 custom_dict/ 后刷新词典缓存。

    所有校验在写目标文件前完成；写入失败保留旧文件。同名上传经 os.replace 原子替换。
    """
    if not isinstance(raw, (bytes, bytearray)):
        raise DictionaryValidationError("上传内容必须是 JSON 文件")
    raw = bytes(raw)
    if not raw:
        raise DictionaryValidationError("文件为空，无法作为词典")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise DictionaryValidationError(f"文件超过 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB 上限")
    name = custom_dict_filename(filename)
    rows = parse_custom_dict_bytes(name, raw)
    with _CUSTOM_LOCK:
        _CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
        # Windows 文件系统大小写不敏感；拒绝与现存另一份文件只差大小写的名字。
        for existing in _CUSTOM_DIR.glob("*.json"):
            if existing.stem != name and existing.stem.lower() == name.lower():
                raise DictionaryValidationError(
                    f"已存在仅大小写不同的词典文件 {existing.name}，请改名后再上传"
                )
        target = (_CUSTOM_DIR / f"{name}.json").resolve()
        target.relative_to(_CUSTOM_DIR.resolve())  # 路径安全兜底
        previous = target.read_bytes() if target.is_file() else None
        existed = previous is not None
        fd, tmp_name = tempfile.mkstemp(prefix=f".{name}.", suffix=".upload", dir=_CUSTOM_DIR)
        tmp_path = Path(tmp_name)
        saved = False
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, target)
            saved = True
            refresh_custom_dicts()
            # refresh 不抛异常也可能因保存前出现大小写冲突等把新文件当作无效跳过。
            catalog = {item["name"] for item in get_dictionary_catalog() if not item["builtin"]}
            if name not in catalog:
                raise DictionaryValidationError("词典保存后未能载入，请检查文件内容与插件日志")
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink()
            if saved:
                # 替换后刷新失败时恢复旧版本（或移除本次新建的文件），并再同步一次。
                if previous is not None:
                    restore_fd, restore_name = tempfile.mkstemp(prefix=f".{name}.restore.", dir=_CUSTOM_DIR)
                    restore_path = Path(restore_name)
                    with os.fdopen(restore_fd, "wb") as fh:
                        fh.write(previous)
                    os.replace(restore_path, target)
                elif target.exists():
                    target.unlink()
                try:
                    refresh_custom_dicts()
                except Exception:
                    logger.error("Wordle 词典上传回滚后刷新失败", exc_info=True)
            raise
        answers = sum(1 for row in rows if row[4])
        return {
            "name": name, "entries": len(rows), "answerable": answers,
            "guess_only": len(rows) - answers, "replaced": existed,
        }


def _scope_names(dic_name: str | Sequence[str] | None) -> list[str] | None:
    """None=全部词典；字符串或字符串序列=限定词典集合，去重保序。"""
    if dic_name is None:
        return None
    if isinstance(dic_name, str):
        return [dic_name]
    return list(dict.fromkeys(str(name) for name in dic_name))


def _placeholders(items: Sequence[str]) -> str:
    return ",".join("?" for _ in items)


def legal_word(word: str) -> bool:
    """拼写检查器判定是否为合法英文单词。"""
    return not _get_spell().unknown((word,))


def is_valid_guess(word: str, dic_name: str | Sequence[str] | None = None) -> bool:
    """可猜英文词或指定词典集合中的任意词形；None 表示全部词典。"""
    word = word.lower()
    if legal_word(word):
        return True
    names = _scope_names(dic_name)
    if names == []:
        return False
    db_filter = "" if names is None else f" AND dict_name IN ({_placeholders(names)})"
    params = [word, *(names or ()), word, *(names or ())]
    with _get_conn() as conn:
        row = conn.execute(
            f"SELECT 1 FROM words WHERE LOWER(word)=?{db_filter} "
            f"UNION SELECT 1 FROM custom_words WHERE LOWER(word)=?{db_filter} LIMIT 1",
            params,
        ).fetchone()
    return row is not None


def random_word(dic_name: str | Sequence[str] = "CET4", word_length: int = 5) -> tuple[str, str]:
    """从指定词典或词典集合中没有按答案被屏蔽的词里随机取词，按小写去重。"""
    names = _scope_names(dic_name)
    if names == []:
        raise ValueError("未选择可用词典，请在插件配置中至少选择一个词典")
    db_filter = "" if names is None else f" AND dict_name IN ({_placeholders(names)})"
    params = [word_length, *(names or ()), word_length, *(names or ())]
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT word, meaning FROM ("
            f"SELECT word, meaning FROM words WHERE length=?{db_filter} "
            "UNION ALL "
            f"SELECT word, meaning FROM custom_words WHERE length=? AND answerable=1{db_filter}"
            ") GROUP BY LOWER(word) ORDER BY RANDOM() LIMIT 1",
            params,
        ).fetchone()
    if row is None:
        scope = "所有词典" if names is None else "已选词典（" + "、".join(names) + "）"
        raise ValueError(f"{scope}中不存在长度为 {word_length} 的答案词")
    return row["word"], row["meaning"]


def save_png(img: Image.Image) -> BytesIO:
    """PIL 图像转 RGBA PNG 字节流。"""
    img = img.convert("RGBA")
    output = BytesIO()
    img.save(output, format="png")
    output.seek(0)
    return output


def words_of_length(
    dic_name: str | Sequence[str] | None = None, word_length: int = 5
) -> list[str]:
    """Absurdle 与每日挑战候选池：指定词典集合或全部词典，按小写去重。"""
    names = _scope_names(dic_name)
    if names == []:
        return []
    db_filter = "" if names is None else f" AND dict_name IN ({_placeholders(names)})"
    params = [word_length, *(names or ()), word_length, *(names or ())]
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT LOWER(word) FROM words WHERE length=? "
            f"{db_filter} UNION SELECT DISTINCT LOWER(word) FROM custom_words "
            f"WHERE length=? AND answerable=1{db_filter}",
            params,
        ).fetchall()
    return sorted(r[0] for r in rows)


def meaning_of(word: str, dic_name: str | Sequence[str] | None = None) -> str:
    """取指定词典范围内第一个非空释义，供 Absurdle 获胜/结束揭晓。"""
    names = _scope_names(dic_name)
    if names == []:
        return ""
    db_filter = "" if names is None else f" AND dict_name IN ({_placeholders(names)})"
    with _get_conn() as conn:
        for table in ("words", "custom_words"):
            answerable_clause = "AND answerable=1 " if table == "custom_words" else ""
            params = [word.lower(), *(names or ())]
            row = conn.execute(
                f"SELECT meaning FROM {table} WHERE LOWER(word)=? "
                f"AND meaning IS NOT NULL AND meaning!='' {answerable_clause}{db_filter} LIMIT 1",
                params,
            ).fetchone()
            if row:
                return row["meaning"]
    return ""


def random_word_all(
    min_len: int = 3, max_len: int = 8, dic_name: str | Sequence[str] | None = None
) -> tuple[str, str]:
    """从指定词典集合（或全部词典）随机选一个长度区间内的答案词。"""
    names = _scope_names(dic_name)
    if names == []:
        raise ValueError("未选择可用词典，请在插件配置中至少选择一个词典")
    db_filter = "" if names is None else f" AND dict_name IN ({_placeholders(names)})"
    params = [min_len, max_len, *(names or ()), min_len, max_len, *(names or ())]
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT word, meaning FROM ("
            f"SELECT word, meaning FROM words WHERE length BETWEEN ? AND ?{db_filter} "
            "UNION ALL "
            "SELECT word, meaning FROM custom_words WHERE length BETWEEN ? AND ? "
            f"AND answerable=1{db_filter}"
            ") GROUP BY LOWER(word) ORDER BY RANDOM() LIMIT 1",
            params,
        ).fetchone()
    if row is None:
        scope = "所有词典" if names is None else "已选词典（" + "、".join(names) + "）"
        raise ValueError(f"{scope}中不存在长度为 {min_len}-{max_len} 的答案词")
    return row["word"], row["meaning"]


def load_font(name: str, size: int) -> ImageFont.FreeTypeFont:
    """从打包字体目录加载 TTF 字体。"""
    font_path = fonts_dir / name
    return ImageFont.truetype(str(font_path), size, encoding="utf-8")
