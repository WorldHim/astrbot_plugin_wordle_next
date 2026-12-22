"""测试隔离：AstrBot 数据和词库副本写入本目录下的临时区。"""

import importlib
import os
import shutil
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = Path(__file__).resolve().parent / "_scratch"
SCRATCH.mkdir(exist_ok=True)
os.environ["ASTRBOT_ROOT"] = str(SCRATCH)
if str(ROOT) in sys.path:
    # 插件内的 wordcloud.py 不能被误认为第三方 wordcloud 包。
    sys.path.remove(str(ROOT))
sys.path.insert(0, str(ROOT.parent))
DEPS = SCRATCH / "deps"
if DEPS.exists():
    sys.path.insert(0, str(DEPS))


@pytest.fixture
def tmp_path():
    """创建权限可正常继承的独立目录；Windows pytest 的 0700 目录可能拒绝子目录。"""
    path = SCRATCH / uuid.uuid4().hex
    path.mkdir()
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def wordle_env(tmp_path, monkeypatch):
    """每例独立的自定义词典、统计与运行时 SQLite，防止污染仓库和真实数据目录。"""
    for name in list(sys.modules):
        if name == "v2" or name.startswith("v2."):
            sys.modules.pop(name, None)
    ds = importlib.import_module("v2.data_source")
    data_root = tmp_path / "data"
    custom = data_root / "plugin_data" / ds.PLUGIN_DATA_NAME / "custom_dict"
    custom.mkdir(parents=True)
    plugin_dir = data_root / "plugin_data" / ds.PLUGIN_DATA_NAME
    db = plugin_dir / "wordle.db"
    monkeypatch.setattr(ds, "_DB_PATH", db)
    monkeypatch.setattr(ds, "words_dir", plugin_dir)
    monkeypatch.setattr(ds, "get_astrbot_plugin_data_path", lambda: str(data_root / "plugin_data"))
    monkeypatch.setattr(ds, "_CUSTOM_DIR", custom)
    ds._dic_list = None
    return ds


@pytest.fixture
def bare_ds(wordle_env, monkeypatch):
    """独立测试自定义词典的加载行为，不依赖插件主入口。"""
    ds = wordle_env
    monkeypatch.setattr(
        ds,
        "CustomDictEntry",
        lambda **kw: type("E", (), {"meaning": kw.get("meaning", kw.get("中释", ""))})(),
    )
    return ds
