"""插件数据目录合规性与旧 wordle_data 兼容迁移回归。"""
from __future__ import annotations

import asyncio
import importlib
import json
from pathlib import Path
from types import SimpleNamespace


def _write_dict(path: Path, word: str = "apple", meaning: str = "苹果") -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps({word: {"中释": meaning}}, ensure_ascii=False).encode("utf-8")
    path.write_bytes(raw)
    return raw


def _dirs(ds, tmp_path):
    plugin_root = tmp_path / "data" / "plugin_data"
    return (
        plugin_root / ds.PLUGIN_DATA_NAME,
        plugin_root / ds.LEGACY_DATA_NAME,
    )


def test_new_install_uses_official_plugin_directory(wordle_env, tmp_path):
    ds = wordle_env
    new_dir, legacy = _dirs(ds, tmp_path)
    assert ds._get_data_dir() == new_dir
    assert new_dir.name == "astrbot_plugin_wordle_next"
    ds.refresh_custom_dicts()
    ds.save_custom_dict("school.json", json.dumps({"apple": {"中释": "苹果"}}, ensure_ascii=False).encode())
    assert (new_dir / "custom_dict" / "school.json").is_file()
    assert ds._DB_PATH.parent == new_dir
    assert not legacy.exists(), "全新安装不应创建旧 wordle_data 目录"


def test_legacy_dicts_and_stats_migrate_without_db_or_deleting_source(wordle_env, tmp_path):
    ds = wordle_env
    new_dir, legacy = _dirs(ds, tmp_path)
    legacy_dir = legacy / "custom_dict"
    raw_school = _write_dict(legacy_dir / "school.json", "apple", "苹果")
    raw_fruits = _write_dict(legacy_dir / "fruits.json", "grape", "葡萄")
    stats = {"sess": {"apple": 3, "grape": 2}}
    stats_raw = json.dumps(stats, ensure_ascii=False).encode("utf-8")
    (legacy / "wordle_stats.json").write_bytes(stats_raw)
    (legacy / "wordle.db").write_bytes(b"old db must not be copied")
    legacy_dir.mkdir(exist_ok=True)
    report = ds.migrate_legacy_data_dir()
    assert sorted(report["copied_dicts"]) == ["fruits.json", "school.json"]
    assert report["stats_copied"] and not report["errors"]
    assert (new_dir / "custom_dict" / "school.json").read_bytes() == raw_school
    assert (new_dir / "custom_dict" / "fruits.json").read_bytes() == raw_fruits
    assert (new_dir / "wordle_stats.json").read_bytes() == stats_raw
    assert not (new_dir / "wordle.db").exists(), "旧索引不直接复制，应由词典重建"
    # 源目录与源文件保留，便于降级 v2 或人工核对。
    assert legacy.exists() and (legacy / "wordle.db").exists()
    assert (legacy_dir / "school.json").read_bytes() == raw_school
    assert (legacy / "wordle_stats.json").read_bytes() == stats_raw
    # 新目录加载迁移后的词典并重建 SQLite。
    assert ds.random_word("school", 5) == ("apple", "苹果")
    assert ds.random_word("fruits", 5) == ("grape", "葡萄")
    assert ds._DB_PATH.is_file()


def test_migration_never_overwrites_newer_official_data(wordle_env, tmp_path):
    ds = wordle_env
    new_dir, legacy = _dirs(ds, tmp_path)
    _write_dict(new_dir / "custom_dict" / "school.json", "apple", "新苹果")
    _write_dict(legacy / "custom_dict" / "school.json", "apple", "旧苹果")
    _write_dict(legacy / "custom_dict" / "fruits.json", "grape", "葡萄")
    (new_dir / "wordle_stats.json").write_text('{"new": {"apple": 9}}', encoding="utf-8")
    (legacy / "wordle_stats.json").write_text('{"old": {"apple": 1}}', encoding="utf-8")
    report = ds.migrate_legacy_data_dir()
    assert report["copied_dicts"] == ["fruits.json"]
    assert report["skipped_dicts"] == ["school.json"]
    assert report["stats_skipped"] and not report["stats_copied"]
    assert "新苹果" in (new_dir / "custom_dict" / "school.json").read_text(encoding="utf-8")
    assert json.loads((new_dir / "wordle_stats.json").read_text(encoding="utf-8")) == {"new": {"apple": 9}}


def test_migration_treats_case_only_name_as_conflict(wordle_env, tmp_path, monkeypatch):
    ds = wordle_env
    new_dir, legacy = _dirs(ds, tmp_path)
    _write_dict(new_dir / "custom_dict" / "School.json", "apple", "新苹果")
    _write_dict(legacy / "custom_dict" / "school.json", "apple", "旧苹果")
    monkeypatch.setattr(ds, "logger", SimpleNamespace(info=lambda *a, **k: None, warning=lambda *a, **k: None))
    report = ds.migrate_legacy_data_dir()
    assert report["skipped_dicts"] == ["school.json"] and not report["copied_dicts"]
    # 无论 Windows 大小写不敏感还是 Linux 大小写敏感，都不得新建小写 school.json。
    files = {p.name for p in (new_dir / "custom_dict").glob("*.json")}
    assert files == {"School.json"}
    assert "新苹果" in (new_dir / "custom_dict" / "School.json").read_text(encoding="utf-8")


def test_migration_is_idempotent_and_ignores_non_json_or_symlink(wordle_env, tmp_path):
    ds = wordle_env
    new_dir, legacy = _dirs(ds, tmp_path)
    _write_dict(legacy / "custom_dict" / "school.json")
    (legacy / "custom_dict" / "notes.txt").write_text("not a dictionary", encoding="utf-8")
    (legacy / "custom_dict" / ".hidden.json").write_text("{}", encoding="utf-8")
    first = ds.migrate_legacy_data_dir()
    assert first["copied_dicts"] == ["school.json"]
    first_bytes = {p.name: p.read_bytes() for p in (new_dir / "custom_dict").glob("*.json")}
    second = ds.migrate_legacy_data_dir()
    assert second["copied_dicts"] == [] and second["stats_copied"] is False
    assert second["skipped_dicts"] == ["school.json"]
    assert {p.name: p.read_bytes() for p in (new_dir / "custom_dict").glob("*.json")} == first_bytes
    assert not (new_dir / "custom_dict" / "notes.txt").exists()
    assert not list((new_dir / "custom_dict").glob("*.migrate"))


def test_single_file_failure_is_non_fatal_and_retryable(wordle_env, tmp_path, monkeypatch):
    ds = wordle_env
    new_dir, legacy = _dirs(ds, tmp_path)
    _write_dict(legacy / "custom_dict" / "school.json")
    _write_dict(legacy / "custom_dict" / "fruits.json")
    (legacy / "wordle_stats.json").write_text('{"s": {"apple": 1}}', encoding="utf-8")
    real_copy = ds._copy_file_atomic_if_absent
    calls = {"n": 0}

    def flaky(src, dest_dir, *, suffix):
        if src.name == "school.json" and calls["n"] == 0:
            calls["n"] += 1
            raise OSError("simulated disk full")
        return real_copy(src, dest_dir, suffix=suffix)

    monkeypatch.setattr(ds, "_copy_file_atomic_if_absent", flaky)
    report = ds.migrate_legacy_data_dir()
    assert report["copied_dicts"] == ["fruits.json"] and report["stats_copied"]
    assert report["errors"] == [{"file": "school.json", "error": "simulated disk full"}]
    assert (legacy / "custom_dict" / "school.json").is_file()
    assert not (new_dir / "custom_dict" / "school.json").exists()
    assert not list((new_dir / "custom_dict").glob("*.migrate"))
    retry = ds.migrate_legacy_data_dir()
    assert retry["copied_dicts"] == ["school.json"] and not retry["errors"]
    assert (new_dir / "custom_dict" / "school.json").is_file()


def test_plugin_startup_runs_migration_before_loading_dicts(wordle_env, tmp_path, monkeypatch):
    ds = wordle_env
    new_dir, legacy = _dirs(ds, tmp_path)
    _write_dict(legacy / "custom_dict" / "school.json", "apple", "苹果")
    main = importlib.import_module("v2.main")
    plugin = main.WordlePlugin(SimpleNamespace(), {})
    try:
        assert "school" in ds.get_dic_list()
        assert plugin._games == {}
        assert (new_dir / "custom_dict" / "school.json").is_file()
    finally:
        asyncio.run(plugin.terminate())
