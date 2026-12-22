"""Wordle 数据层：词典、校验与取词。"""

import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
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


def _get_data_dir() -> Path:
    """官方插件数据根目录：data/plugin_data/<插件名>（词典、统计、运行时数据库）。"""
    return Path(get_astrbot_plugin_data_path()) / PLUGIN_DATA_NAME


def _get_legacy_data_dir() -> Path:
    """旧版共享式数据目录，仅用于一次性兼容迁移；保留原目录供降级 v2 使用。"""
    return Path(get_astrbot_plugin_data_path()) / LEGACY_DATA_NAME


# 与 metadata.yaml 的 name 保持一致；AstrBot 的 StarTools.get_data_dir()/卸载清理均使用该目录名。
PLUGIN_DATA_NAME = "astrbot_plugin_wordle_next"
LEGACY_DATA_NAME = "wordle_data"
words_dir = _get_data_dir()
_DB_PATH = words_dir / "wordle.db"  # 运行时自建 SQLite，不再内置词条
_CUSTOM_DIR = _get_data_dir() / "custom_dict"

# 外置 ECDICT 词典只通过专用 GitHub Release（dict-assets）附件发布。
DICT_RELEASE_TAG = "dict-assets"
DICTIONARY_NAMES: tuple[str, ...] = (
    "zk", "gk", "ky", "cet4", "cet6", "toefl", "ielts", "gre",
)
DICTIONARY_TITLES: dict[str, str] = {
    "zk": "中考核心词汇（ECDICT zk 标签）",
    "gk": "高考词汇（ECDICT gk 标签）",
    "ky": "考研词汇（ECDICT ky 标签）",
    "cet4": "大学英语四级（ECDICT cet4 标签）",
    "cet6": "大学英语六级（ECDICT cet6 标签）",
    "toefl": "托福词汇（ECDICT toefl 标签）",
    "ielts": "雅思词汇（ECDICT ielts 标签）",
    "gre": "GRE 词汇（ECDICT gre 标签）",
}
DEFAULT_REPO = "WorldHim/astrbot_plugin_wordle_next"
DEFAULT_MANIFEST_URL = (
    f"https://github.com/{DEFAULT_REPO}/releases/download/{DICT_RELEASE_TAG}/manifest.json"
)
MAX_MANIFEST_BYTES = 512 * 1024
DOWNLOAD_TIMEOUT = 15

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
MAX_DOWNLOAD_BYTES = MAX_UPLOAD_BYTES


def validate_custom_dict_name(dict_name: str, *, reserved: set[str] | None = None) -> str:
    """词典名由文件名 stem 得出；只允许 ASCII 字母数字。"""
    if not isinstance(dict_name, str) or not re.fullmatch(r"[A-Za-z0-9]+", dict_name):
        raise DictionaryValidationError("文件名只能包含英文字母和数字，扩展名须为 .json")
    if reserved:
        if dict_name.casefold() in {name.casefold() for name in reserved}:
            raise DictionaryValidationError("与当前词典重名，请使用其它文件名")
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
    # 仓库不再内置词典：确保空 words 表存在，并清理旧版本遗留的随附词条。
    conn.execute(
        "CREATE TABLE IF NOT EXISTS words (dict_name TEXT NOT NULL, word TEXT NOT NULL, meaning TEXT, length INTEGER NOT NULL)"
    )
    with conn:
        conn.execute("DELETE FROM words")
        conn.execute("DELETE FROM custom_words")
    valid: dict[str, list[tuple[str, str, str, int, int]]] = {}
    for f in sorted(_CUSTOM_DIR.glob("*.json")):
        dict_name = f.stem
        try:
            valid[dict_name] = _parse_custom_dict(dict_name, f)
        except Exception as exc:  # 单份文件失败不能阻塞启动或其它词典
            logger.warning("Wordle 自定义词典 %s 无效，已跳过：%s", f.name, exc)
        # 大小写不敏感文件系统上同一词典只保留一个规范文件，后出现的覆盖前值。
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
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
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


def _copy_file_atomic_if_absent(src: Path, dest_dir: Path, *, suffix: str) -> bool:
    """复制单个常规文件到 dest_dir，目标已存在则跳过；失败不留下临时文件。"""
    if not src.is_file() or src.is_symlink():
        return False
    dest = dest_dir / src.name
    if dest.exists():
        return False
    dest_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{src.name}.", suffix=suffix, dir=dest_dir)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out, src.open("rb") as inp:
            shutil.copyfileobj(inp, out)
            out.flush()
            os.fsync(out.fileno())
        if dest.exists():
            return False
        os.replace(tmp_path, dest)
        return True
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def migrate_legacy_data_dir() -> dict:
    """将旧目录 wordle_data 的用户数据复制到官方插件目录；不覆盖新数据、不删除旧目录。

    只复制 custom_dict/*.json 与 wordle_stats.json；wordle.db 是可重建索引，不复制。
    单文件失败只记录并继续，旧文件保持不变，下次启动可重试。返回迁移摘要便于日志/测试。
    """
    legacy = _get_legacy_data_dir()
    target = _get_data_dir()
    report: dict = {
        "source_dir": str(legacy),
        "target_dir": str(target),
        "copied_dicts": [],
        "skipped_dicts": [],
        "errors": [],
        "stats_copied": False,
        "stats_skipped": False,
    }
    with _CUSTOM_LOCK:
        try:
            if not legacy.is_dir():
                return report
            legacy_custom = legacy / "custom_dict"
            target_custom = target / "custom_dict"
            if legacy_custom.is_dir():
                existing = {
                    p.name.casefold() for p in target_custom.iterdir()
                    if p.is_file() and p.name.lower().endswith(".json")
                } if target_custom.is_dir() else set()
                for src in sorted(legacy_custom.iterdir(), key=lambda p: p.name):
                    if not src.is_file() or src.is_symlink() or not src.name.lower().endswith(".json"):
                        continue
                    if src.name.startswith("."):
                        continue  # 上传/恢复过程留下的隐藏临时文件不迁移
                    if src.name.casefold() in existing:
                        report["skipped_dicts"].append(src.name)
                        continue
                    try:
                        copied = _copy_file_atomic_if_absent(src, target_custom, suffix=".migrate")
                    except OSError as exc:
                        report["errors"].append({"file": src.name, "error": str(exc)})
                        logger.warning("Wordle 旧词典迁移失败，保留旧文件：%s（%s）", src.name, exc)
                        continue
                    if copied:
                        report["copied_dicts"].append(src.name)
                        existing.add(src.name.casefold())
                    else:
                        report["skipped_dicts"].append(src.name)
            legacy_stats = legacy / "wordle_stats.json"
            if legacy_stats.is_file() and not legacy_stats.is_symlink():
                target_stats = target / "wordle_stats.json"
                if target_stats.exists():
                    report["stats_skipped"] = True
                else:
                    try:
                        report["stats_copied"] = _copy_file_atomic_if_absent(
                            legacy_stats, target, suffix=".migrate"
                        )
                    except OSError as exc:
                        report["errors"].append({"file": legacy_stats.name, "error": str(exc)})
                        logger.warning("Wordle 旧统计迁移失败，保留旧文件：%s（%s）", legacy_stats.name, exc)
                    else:
                        if not report["stats_copied"]:
                            report["stats_skipped"] = True
        except OSError as exc:
            report["errors"].append({"file": "wordle_data", "error": str(exc)})
            logger.warning("Wordle 读取旧数据目录 %s 失败，跳过迁移：%s", legacy, exc)
    if report["copied_dicts"] or report["stats_copied"]:
        logger.info(
            "Wordle 已把旧目录 wordle_data 中的 %d 份词典%s复制到 %s；旧目录保留",
            len(report["copied_dicts"]),
            "和词云统计" if report["stats_copied"] else "",
            target,
        )
    if report["skipped_dicts"] or report["stats_skipped"]:
        logger.info(
            "Wordle 旧目录迁移跳过已存在的新数据：%s%s",
            ", ".join(report["skipped_dicts"]) or "无词典",
            "；统计文件已存在" if report["stats_skipped"] else "",
        )
    return report


def _get_dic_list() -> list[str]:
    """查已加载的全部外置/自定义词典名（去重排序；无内置词典）。"""
    with _get_conn_with_sync() as conn:
        rows = conn.execute(
            "SELECT DISTINCT dict_name FROM custom_words ORDER BY dict_name"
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
    """供 WebUI 展示的已加载词典清单（全部为外置/自定义词典）。"""
    catalog: list[dict] = []
    with _get_conn() as conn:
        custom = conn.execute(
            "SELECT dict_name, COUNT(*) AS entries, SUM(CASE WHEN answerable = 1 THEN 1 ELSE 0 END) AS answers "
            "FROM custom_words GROUP BY dict_name ORDER BY dict_name"
        ).fetchall()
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
            catalog = {item["name"] for item in get_dictionary_catalog()}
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


class DictionaryDeleteError(ValueError):
    """删除词典失败或词典不可删除；消息可安全展示给用户。"""


class DictionarySearchError(ValueError):
    """浏览搜索参数无效或词典不可查询；消息可安全展示给用户。"""


def _resolve_installed_dictionary(dict_name: str) -> tuple[str, Path]:
    """在已载入目录中查找词典文件；只接受 _CUSTOM_DIR 下的直接 .json 常规文件。"""
    if not isinstance(dict_name, str) or not re.fullmatch(r"[A-Za-z0-9]+", dict_name):
        raise DictionaryDeleteError("词典名无效：只能包含英文字母和数字")
    if not _CUSTOM_DIR.is_dir():
        raise DictionaryDeleteError(f"词典「{dict_name}」不存在或未安装")
    exact: list[tuple[str, Path]] = []
    folded: list[tuple[str, Path]] = []
    for path in _CUSTOM_DIR.iterdir():
        if (
            path.is_file()
            and not path.is_symlink()
            and not path.name.startswith(".")
            and path.suffix.lower() == ".json"
            and re.fullmatch(r"[A-Za-z0-9]+", path.stem)
        ):
            if path.stem == dict_name:
                exact.append((path.stem, path))
            elif path.stem.casefold() == dict_name.casefold():
                folded.append((path.stem, path))
    matches = exact or folded
    if len(matches) != 1:
        raise DictionaryDeleteError(f"词典「{dict_name}」不存在或未安装")
    return matches[0]


def delete_custom_dict(dict_name: str) -> dict:
    """删除已安装的外置/自定义词典文件并重建索引；刷新失败时恢复原文件。

    只删除插件数据目录 custom_dict 下的单个 JSON，不触碰统计与其它词典。
    """
    with _CUSTOM_LOCK:
        name, path = _resolve_installed_dictionary(dict_name)
        catalog = {item["name"]: item for item in get_dictionary_catalog()}
        item = catalog.get(name)
        if item is None:
            raise DictionaryDeleteError(f"词典「{name}」未成功载入，无法删除")
        try:
            original = path.read_bytes()
        except OSError as exc:
            raise DictionaryDeleteError(f"读取词典「{name}」失败，未删除：{exc}") from exc
        restored = False
        try:
            os.remove(path)
            refresh_custom_dicts()
        except Exception as exc:  # 删除后刷新失败必须尽量恢复，不能留下半删除状态
            try:
                _CUSTOM_DIR.mkdir(parents=True, exist_ok=True)
                fd, tmp_name = tempfile.mkstemp(prefix=f".{name}.restore.", dir=_CUSTOM_DIR)
                tmp_path = Path(tmp_name)
                try:
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(original)
                        fh.flush()
                        os.fsync(fh.fileno())
                    os.replace(tmp_path, path)
                finally:
                    if tmp_path.exists():
                        tmp_path.unlink()
                refresh_custom_dicts()
                restored = True
            except Exception:
                logger.error("Wordle 删除词典 %s 后恢复原文件失败", name, exc_info=True)
            if restored:
                raise DictionaryDeleteError(f"删除词典「{name}」失败，已恢复原词典") from exc
            raise DictionaryDeleteError(f"删除词典「{name}」失败，请查看插件日志") from exc
        return {"name": name, "entries": item["entries"], "size": len(original)}


def _parse_search_int(value, *, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        raise DictionarySearchError(f"{name} 必须是整数")
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if not isinstance(value, int):
        raise DictionarySearchError(f"{name} 必须是整数")
    if not minimum <= value <= maximum:
        raise DictionarySearchError(f"{name} 必须在 {minimum}～{maximum} 之间")
    return value


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search_dictionary_entries(
    dict_name: str,
    *,
    query: str = "",
    length: int | str | None = None,
    kind: str = "all",
    pattern: dict | None = None,
    page: int | str = 1,
    page_size: int | str = 50,
) -> dict:
    """浏览/搜索指定词典：中英文子串 + 游戏三色反馈模式，支持长度、类型与分页。

    pattern={"guess": "crane", "states": [0, 2, 2, 2, 2]} 时，返回对 guess 会产生
    完全相同反馈（0=位置正确/绿、1=字母正确但位置不对/黄、2=字母不正确/灰）的词条。
    """
    from .engine import _pattern

    if not isinstance(dict_name, str) or not re.fullmatch(r"[A-Za-z0-9]+", dict_name):
        raise DictionarySearchError("词典名无效：只能包含英文字母和数字")
    if query is None:
        query = ""
    if not isinstance(query, str):
        raise DictionarySearchError("关键词必须是字符串")
    query = query.strip()
    if len(query) > 100:
        raise DictionarySearchError("关键词过长（最多 100 个字符）")

    effective_length: int | None = None
    if length not in (None, "", "all", "ALL", "All"):
        effective_length = _parse_search_int(length, name="length", minimum=3, maximum=10)

    if kind is None or kind == "":
        kind = "all"
    if kind not in ("all", "answerable", "guess_only"):
        raise DictionarySearchError("类型筛选只支持 all、answerable 或 guess_only")

    page_num = _parse_search_int(page, name="page", minimum=1, maximum=10**9)
    size = _parse_search_int(page_size, name="page_size", minimum=1, maximum=100)

    pattern_out: dict | None = None
    feedback_guess = ""
    feedback_states: tuple[int, ...] = ()
    if pattern not in (None, {}):
        if not isinstance(pattern, dict):
            raise DictionarySearchError("反馈模式格式无效")
        guess = pattern.get("guess")
        states = pattern.get("states")
        if not isinstance(guess, str) or not re.fullmatch(r"[A-Za-z]{3,10}", guess):
            raise DictionarySearchError("反馈模式需要 3～10 个英文字母的完整猜测单词")
        if not isinstance(states, list) or len(states) != len(guess):
            raise DictionarySearchError("反馈状态数量必须与猜测单词长度一致")
        normalized: list[int] = []
        for value in states:
            if isinstance(value, bool) or not isinstance(value, int) or value not in (0, 1, 2):
                raise DictionarySearchError("反馈状态只能是 0（位置正确）、1（字母正确）或 2（字母不正确）")
            normalized.append(value)
        feedback_guess = guess.lower()
        feedback_states = tuple(normalized)
        if effective_length is not None and effective_length != len(feedback_guess):
            raise DictionarySearchError(
                f"长度筛选 {effective_length} 与反馈猜测长度 {len(feedback_guess)} 不一致"
            )
        effective_length = len(feedback_guess)
        pattern_out = {"guess": feedback_guess, "states": normalized}

    with _CUSTOM_LOCK:
        installed = {item["name"] for item in get_dictionary_catalog()}
        if dict_name not in installed:
            # 大小写不敏感的唯一匹配同样接受，响应使用实际词典名。
            candidates = [name for name in installed if name.casefold() == dict_name.casefold()]
            if len(candidates) != 1:
                raise DictionarySearchError(f"词典「{dict_name}」不存在或未安装")
            dict_name = candidates[0]
        where = ["dict_name=?"]
        params: list = [dict_name]
        if effective_length is not None:
            where.append("length=?")
            params.append(effective_length)
        if kind == "answerable":
            where.append("answerable=1")
        elif kind == "guess_only":
            where.append("answerable=0")
        if query:
            needle = f"%{_like_escape(query.lower())}%"
            where.append("(LOWER(word) LIKE ? ESCAPE '\\' OR LOWER(COALESCE(meaning,'')) LIKE ? ESCAPE '\\')")
            params.extend([needle, needle])
        where_sql = " AND ".join(where)
        order_sql = "ORDER BY LOWER(word), word"
        with _get_conn() as conn:
            if pattern_out is None:
                total = conn.execute(
                    f"SELECT COUNT(*) FROM custom_words WHERE {where_sql}", params
                ).fetchone()[0]
                offset = (page_num - 1) * size
                rows = conn.execute(
                    "SELECT word, meaning, length, answerable FROM custom_words "
                    f"WHERE {where_sql} {order_sql} LIMIT ? OFFSET ?",
                    [*params, size, offset],
                ).fetchall()
            else:
                candidates = conn.execute(
                    "SELECT word, meaning, length, answerable FROM custom_words "
                    f"WHERE {where_sql} {order_sql}",
                    params,
                ).fetchall()
                matched = [
                    row for row in candidates
                    if _pattern(feedback_guess, row["word"].lower()) == feedback_states
                ]
                total = len(matched)
                offset = (page_num - 1) * size
                rows = matched[offset : offset + size]
    entries = [
        {
            "word": row["word"],
            "meaning": row["meaning"] or "",
            "length": row["length"],
            "answerable": bool(row["answerable"]),
        }
        for row in rows
    ]
    total_pages = max(1, math.ceil(total / size)) if total else 1
    return {
        "dictionary": dict_name,
        "query": query,
        "length": effective_length,
        "kind": kind,
        "pattern": pattern_out,
        "page": page_num,
        "page_size": size,
        "total": total,
        "total_pages": total_pages,
        "entries": entries,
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
    params = [word, *(names or ())]
    with _get_conn() as conn:
        row = conn.execute(
            f"SELECT 1 FROM custom_words WHERE LOWER(word)=?{db_filter} LIMIT 1",
            params,
        ).fetchone()
    return row is not None


def random_word(dic_name: str | Sequence[str] | None = None, word_length: int = 5) -> tuple[str, str]:
    """从已安装词典或指定词典集合中随机取作答案词，按小写去重；空集合明确提示。"""
    names = _scope_names(dic_name)
    if names == []:
        raise ValueError("未选择可用词典，请在 WebUI「词典管理」下载并启用词典")
    if not get_dic_list():
        raise ValueError("尚未安装任何词典，请在 WebUI「词典管理」下载并启用词典")
    db_filter = "" if names is None else f" AND dict_name IN ({_placeholders(names)})"
    params = [word_length, *(names or ())]
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT word, meaning FROM ("
            "SELECT word, meaning FROM custom_words WHERE length=? AND answerable=1"
            f"{db_filter}"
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
    params = [word_length, *(names or ())]
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT LOWER(word) FROM custom_words "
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
        params = [word.lower(), *(names or ())]
        row = conn.execute(
            "SELECT meaning FROM custom_words WHERE LOWER(word)=? "
            f"AND meaning IS NOT NULL AND meaning!='' AND answerable=1{db_filter} LIMIT 1",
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
        raise ValueError("未选择可用词典，请在 WebUI「词典管理」下载并启用词典")
    if not get_dic_list():
        raise ValueError("尚未安装任何词典，请在 WebUI「词典管理」下载并启用词典")
    db_filter = "" if names is None else f" AND dict_name IN ({_placeholders(names)})"
    params = [min_len, max_len, *(names or ())]
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT word, meaning FROM ("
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

class DictionaryCatalogError(ValueError):
    """无法读取或解析外置词典清单；消息可安全展示给用户。"""


def manifest_url() -> str:
    """清单地址：允许测试通过环境变量或 monkeypatch 覆盖。"""
    return os.environ.get("WORDLE_DICT_MANIFEST_URL", DEFAULT_MANIFEST_URL)


_TRUSTED_DOWNLOAD_HOSTS = frozenset({
    "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com",
    "raw.githubusercontent.com", "127.0.0.1", "localhost",
})


def _check_download_url(url: str, what: str) -> None:
    """只接受 HTTPS 且主机在白名单内的地址（含重定向后的地址）。"""
    parsed = urllib.parse.urlparse(url)
    target = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not target:
        raise DictionaryCatalogError(f"{what}地址无效：仅支持 HTTPS 下载")
    if target not in _TRUSTED_DOWNLOAD_HOSTS and not target.endswith(".githubusercontent.com"):
        raise DictionaryCatalogError(f"{what}地址不受信任：{parsed.netloc}")


class _TrustedRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_download_url(newurl, "重定向")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_DOWNLOAD_OPENER = urllib.request.build_opener(_TrustedRedirectHandler)


def _download_bytes(url: str, *, max_bytes: int, what: str) -> bytes:
    """下载受限大小的外部资源；HTTPS、白名单主机、有超时且限制大小。"""
    _check_download_url(url, what)
    req = urllib.request.Request(url, headers={"User-Agent": "astrbot-plugin-wordle-next/3"})
    try:
        with _DOWNLOAD_OPENER.open(req, timeout=DOWNLOAD_TIMEOUT) as resp:
            status = getattr(resp, "status", 200)
            if status >= 400:
                raise DictionaryCatalogError(f"下载{what}失败（HTTP {status}）")
            data = resp.read(max_bytes + 1)
    except DictionaryCatalogError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        raise DictionaryCatalogError(f"下载{what}失败：{reason}") from exc
    if len(data) > max_bytes:
        raise DictionaryCatalogError(f"{what}超过大小上限 {max_bytes // 1024} KB")
    return data


def _parse_manifest(raw: bytes) -> dict:
    try:
        text = raw.decode("utf-8")
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DictionaryCatalogError(f"词典清单不是有效 UTF-8 JSON：{exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("dicts"), list):
        raise DictionaryCatalogError("词典清单格式无效：缺少 dicts 数组")
    entries: list[dict] = []
    seen: set[str] = set()
    for item in data["dicts"]:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or name.lower() not in DICTIONARY_NAMES or name.lower() in seen:
            continue
        name = name.lower()
        filename = item.get("filename")
        if filename != f"{name}.json":
            continue
        sha = item.get("sha256")
        url = item.get("download_url")
        size = item.get("size")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", sha):
            continue
        if not isinstance(url, str) or not url.startswith("https://"):
            continue
        if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_DOWNLOAD_BYTES:
            continue
        entries.append({
            "name": name,
            "title": str(item.get("title") or DICTIONARY_TITLES.get(name, name)),
            "filename": filename,
            "entries": int(item.get("entries") or 0),
            "answerable": int(item.get("answerable") or 0),
            "guess_only": int(item.get("guess_only") or 0),
            "size": size,
            "sha256": sha.lower(),
            "download_url": url,
        })
        seen.add(name)
    if not entries:
        raise DictionaryCatalogError("词典清单中没有可用的受支持词典")
    data = dict(data)
    data["dicts"] = entries
    return data


def fetch_dictionary_manifest() -> dict:
    """读取专用 Release 的 manifest；离线/非法输出转为可读错误。"""
    raw = _download_bytes(manifest_url(), max_bytes=MAX_MANIFEST_BYTES, what="词典清单")
    return _parse_manifest(raw)


def dictionary_catalog_status() -> dict:
    """返回可下载词典清单并附带本地安装状态。"""
    manifest = fetch_dictionary_manifest()
    installed = {item["name"]: item for item in get_dictionary_catalog()}
    items = []
    for entry in manifest["dicts"]:
        item = dict(entry)
        local = installed.get(item["name"])
        if local:
            file_path = (_CUSTOM_DIR / f"{item['name']}.json").resolve()
            try:
                current_sha = hashlib.sha256(file_path.read_bytes()).hexdigest()
            except OSError:
                current_sha = ""
            item["installed"] = True
            item["installed_sha256"] = current_sha
            item["update_available"] = current_sha != item["sha256"]
            item["installed_entries"] = local["entries"]
            item["installed_answerable"] = local["answerable"]
        else:
            item["installed"] = False
            item["update_available"] = False
        items.append(item)
    return {
        "release": manifest.get("release", DICT_RELEASE_TAG),
        "generated_at": manifest.get("generated_at", ""),
        "source": manifest.get("source", {}),
        "dicts": items,
    }


class DictionaryDownloadError(ValueError):
    """下载/校验/安装词典失败；保留原文件，消息可展示。"""


def download_catalog_dictionary(name: str) -> dict:
    """按清单下载指定词典：校验大小与 SHA256 后复用原子保存与缓存刷新。"""
    if not isinstance(name, str) or name.lower() not in DICTIONARY_NAMES:
        raise DictionaryDownloadError("词典名不在可下载清单中")
    manifest = fetch_dictionary_manifest()
    item = next((d for d in manifest["dicts"] if d["name"] == name.lower()), None)
    if item is None:
        raise DictionaryDownloadError(f"词典清单中不存在「{name}」")
    payload = _download_bytes(item["download_url"], max_bytes=MAX_DOWNLOAD_BYTES, what="词典")
    if len(payload) != item["size"]:
        raise DictionaryDownloadError("下载词典大小与清单不一致，已取消安装")
    if hashlib.sha256(payload).hexdigest() != item["sha256"]:
        raise DictionaryDownloadError("下载词典 SHA256 校验失败，已取消安装")
    with _CUSTOM_LOCK:
        result = save_custom_dict(item["filename"], payload)
    result["sha256"] = item["sha256"]
    result["size"] = len(payload)
    result["updated"] = result.pop("replaced")
    return result
