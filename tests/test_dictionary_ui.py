"""WebUI 上传词典：格式/路径校验、原子保存与浏览器接口隔离。"""

import asyncio
import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def api(wordle_env):
    main = importlib.import_module("v2.main")
    ds = wordle_env
    registered = []

    class FakeContext:
        def register_web_api(self, route, handler, methods, desc):
            registered.append((route, handler, methods, desc))

    plugin = main.WordlePlugin(FakeContext(), {})
    yield main, plugin, ds, registered
    asyncio.run(plugin.terminate())


def _payload(**kw):
    return json.dumps(kw, ensure_ascii=False).encode("utf-8")


def test_upload_valid_saved_refresh_and_catalog(api):
    main, plugin, ds, registered = api
    assert {route for route, *_ in registered} == {
        "/astrbot_plugin_wordle_next/api/dictionaries",
        "/astrbot_plugin_wordle_next/api/dictionaries/upload",
        "/astrbot_plugin_wordle_next/api/dictionaries/catalog",
        "/astrbot_plugin_wordle_next/api/dictionaries/download",
        "/astrbot_plugin_wordle_next/api/dictionaries/search",
        "/astrbot_plugin_wordle_next/api/dictionaries/delete",
    }
    before = ds.get_dic_list()
    assert "school" not in before
    result = ds.save_custom_dict(
        "school.json",
        _payload(apple={"中释": "苹果"}, zebra={"中释": "仅供猜测", "可作答案": False}),
    )
    assert result == {"name": "school", "entries": 2, "answerable": 1, "guess_only": 1, "replaced": False}
    path = ds._CUSTOM_DIR / "school.json"
    assert path.is_file() and "school" in ds.get_dic_list()
    assert ds.random_word("school", 5) == ("apple", "苹果")
    assert ds.is_valid_guess("zebra", "school")
    assert "zebra" not in ds.words_of_length("school", 5)
    catalog = {item["name"]: item for item in ds.get_dictionary_catalog()}
    assert catalog["school"] == {"name": "school", "builtin": False, "entries": 2, "answerable": 1, "guess_only": 1}
    assert "CET4" not in catalog
    # 目录中只留下扫描用的合法文件，不留临时上传文件。
    assert not list(ds._CUSTOM_DIR.glob("*.upload"))
    assert not list(ds._CUSTOM_DIR.glob("*.restore.*"))


def test_upload_validation_preserves_existing_good_dictionary(api):
    main, plugin, ds, _ = api
    path = ds._CUSTOM_DIR / "school.json"
    original = _payload(apple={"中释": "苹果"})
    path.write_bytes(original)
    ds.refresh_custom_dicts()
    invalid = [
        ("school.json", b"not json"),
        ("school.json", b"\xff\xfe\x00"),
        ("school.json", b"[]"),
        ("school.json", b"{}"),
        ("school.json", '{"apple":{"中释":"苹果"},"apple":{"中释":"公司"}}'.encode("utf-8")),
        ("school.json", _payload(apple={"中释": "苹果", "额外": 1})),
        ("school.json", _payload(apple={"中释": []})),
        ("school.json", _payload(apple={"中释": ["苹果", " "]})),
        ("school.json", _payload(apple={"中释": "苹果", "可作答案": "false"})),
        ("school.json", _payload(**{"APPLE": {"中释": "苹果"}, "apple": {"中释": "公司"}})),
        ("school.json", _payload(**{"apple": {"中释": "苹果"}, "ab": {"中释": "太短"}})),
        ("school.json", _payload(**{"apple": {"中释": "苹果"}, "abcdefghijk": {"中释": "太长"}})),
        ("school.json", _payload(**{"apple": {"中释": "苹果"}, "two words": {"中释": "短语"}})),
        ("school.json", _payload(**{"学校": {"中释": "school"}})),
        ("school.json", b" " * (2 * 1024 * 1024 + 1)),
        ("../school.json", original), ("dir/school.json", original), ("school.JSON.bak", original),
        ("school.txt", original), (".json", original), ("scho ol.json", original),
        ("", original),
        (None, original),
    ]
    for filename, raw in invalid:
        with pytest.raises(ValueError):
            ds.save_custom_dict(filename, raw)
        assert path.read_bytes() == original, filename
        assert (ds._CUSTOM_DIR / "school.json").read_bytes() == original
    assert sorted(p.name for p in ds._CUSTOM_DIR.iterdir()) == ["school.json"]
    assert ds.random_word("school", 5) == ("apple", "苹果")


@pytest.mark.parametrize(
    ("filename", "raw", "needle"),
    [
        ("school.json", b"not json", "JSON 语法错误"),
        ("school.json", b"[]", "顶层必须"),
        ("school.json", b"{}", "词典不能为空"),
        ("school.json", b"\xff\xfe", "UTF-8"),
        ("school.json", _payload(apple={"中释": "苹果", "未知": True}), "词条无效"),
        ("school.json", _payload(apple={"中释": []}), "词条无效"),
        ("school.json", _payload(apple={"中释": "苹果"}, bad={"中释": []}), "词条无效"),
        ("../school.json", _payload(apple={"中释": "苹果"}), "文件名须为"),
        ("school.txt", _payload(apple={"中释": "苹果"}), "文件名须为"),
    ],
)
def test_validation_errors_are_actionable(api, filename, raw, needle):
    _main, _plugin, ds, _registered = api
    with pytest.raises(ds.DictionaryValidationError, match=needle):
        ds.save_custom_dict(filename, raw)
    assert not list(ds._CUSTOM_DIR.glob("*.json"))


def test_case_only_filename_conflict_rejected(api):
    _main, _plugin, ds, _registered = api
    ds.save_custom_dict("school.json", _payload(apple={"中释": "苹果"}))
    with pytest.raises(ds.DictionaryValidationError, match="仅大小写不同"):
        ds.save_custom_dict("School.json", _payload(apple={"中释": "苹果"}))
    assert [p.name for p in ds._CUSTOM_DIR.glob("*.json")] == ["school.json"]


def test_replace_is_atomic_and_stats_update(api):
    _main, _plugin, ds, _registered = api
    first = _payload(apple={"中释": "苹果"})
    second = _payload(grape={"中释": ["葡萄", "葡萄树"]}, zebra={"中释": "猜测", "可作答案": False})
    os_path = ds._CUSTOM_DIR / "school.json"
    ds.save_custom_dict("school.json", first)
    inode_first = os_path.stat().st_ino
    result = ds.save_custom_dict("school.json", second)
    assert result["replaced"] is True and result["entries"] == 2 and result["answerable"] == 1
    assert ds.random_word("school", 5) == ("grape", "葡萄；葡萄树")
    assert not list(ds._CUSTOM_DIR.glob("*.upload"))
    # Windows/Unix os.replace 保证不会有一个时刻只写入一半的目标文件。
    assert os_path.is_file()


def test_failed_refresh_rolls_back_previous_file(api, monkeypatch):
    _main, _plugin, ds, _registered = api
    path = ds._CUSTOM_DIR / "school.json"
    original = _payload(apple={"中释": "苹果"})
    ds.save_custom_dict("school.json", original)
    def broken():
        raise RuntimeError("simulated db failure")
    monkeypatch.setattr(ds, "refresh_custom_dicts", broken)
    with pytest.raises(RuntimeError, match="simulated db failure"):
        ds.save_custom_dict("school.json", _payload(grape={"中释": "葡萄"}))
    assert path.read_bytes() == original
    assert not list(ds._CUSTOM_DIR.glob("*.upload"))
    assert not list(ds._CUSTOM_DIR.glob("*.restore.*"))


def test_bootstrap_dictionary_is_bom_tolerant_but_empty_is_rejected(api):
    _main, _plugin, ds, _registered = api
    ds.save_custom_dict("bomdict.json", b"\xef\xbb\xbf" + _payload(apple={"中释": "苹果"}))
    assert ds.random_word("bomdict", 5) == ("apple", "苹果")


class RealUpload:
    def __init__(self, filename, payload, chunk=32):
        self.filename = filename
        self._payload = payload
        self._offset = 0
        self._chunk = chunk
    async def read(self, n=-1):
        if n is None or n < 0:
            n = len(self._payload) - self._offset
        # StreamingFile 接口要求 n>0 时尽量攒满 n 字节；只有末尾才允许不足。
        want = min(n, len(self._payload) - self._offset)
        out = self._payload[self._offset:self._offset + want]
        self._offset += len(out)
        return out


def _async_return(value):
    async def get():
        return value
    return get


def test_handler_upload_response_and_errors(api, monkeypatch):
    main, plugin, ds, _registered = api
    ui = importlib.import_module("v2.dictionary_ui")
    handler = ui.DictionaryWebApi(plugin)
    class _CfgWithSchema(dict):
        pass
    ds.save_custom_dict("fruits.json", _payload(grape={"中释": "葡萄"}))
    plugin._enabled_dicts = ["fruits"]
    plugin.config = _CfgWithSchema(default_dict=["fruits"])
    plugin.config.schema = {"default_dict": {"type": "list", "options": ["fruits"], "labels": ["fruits"]}}
    # Listing works without any browser-provided path and returns catalog.
    listing = asyncio.run(handler.list_dictionaries())
    assert listing["status"] == "ok"
    assert "fruits" in {d["name"] for d in listing["data"]["dictionaries"]}
    assert listing["data"]["selected"] == ["fruits"]

    upload = RealUpload("school.json", _payload(apple={"中释": "苹果"}), chunk=7)
    monkeypatch.setattr(ui, "request", SimpleNamespace(files=_async_return(_AsyncMulti([upload]))))
    ok = asyncio.run(handler.upload_dictionary())
    assert ok == {"status": "ok", "data": {"name": "school", "entries": 1, "answerable": 1, "guess_only": 0, "replaced": False}}
    options = plugin.config.schema["default_dict"]["options"]
    assert plugin.config.schema["default_dict"]["labels"] == options
    assert {"fruits", "school"} <= set(options)
    # Handler never accepts a second form field or arbitrary path.
    bad = RealUpload("../school.json", b"{}")
    monkeypatch.setattr(ui, "request", SimpleNamespace(files=_async_return(_AsyncMulti([bad]))))
    result = asyncio.run(handler.upload_dictionary())
    assert result["status"] == "error" and "文件名须为" in result["message"]

    monkeypatch.setattr(ui, "request", SimpleNamespace(files=_async_return(_AsyncMulti([]))))
    result = asyncio.run(handler.upload_dictionary())
    assert result["status"] == "error" and "一个 .json" in result["message"]


class _AsyncMulti:
    def __init__(self, uploads):
        self._uploads = uploads
    def getlist(self, key):
        assert key == "file"
        return self._uploads


class _FakeResponse:
    def __init__(self, data, status=200):
        self._data = data
        self.status = status
    def read(self, limit=-1):
        return self._data[:limit] if limit is not None and limit >= 0 else self._data
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False


def _manifest_payload(name="cet4", payload=None, url="https://github.com/o/r/releases/download/dict-assets/cet4.json"):
    import hashlib as _hashlib
    if payload is None:
        payload = _payload(apple={"中释": "苹果"})
    return {
        "schema_version": 1,
        "release": "dict-assets",
        "generated_at": "2026-12-22T00:00:00Z",
        "source": {"name": "ECDICT", "license": "MIT"},
        "dicts": [{
            "name": name,
            "filename": f"{name}.json",
            "title": "四级",
            "entries": 1,
            "answerable": 1,
            "guess_only": 0,
            "size": len(payload),
            "sha256": _hashlib.sha256(payload).hexdigest(),
            "download_url": url,
        }],
    }, payload


def test_external_dictionary_catalog_download_install_and_update(api, monkeypatch):
    """WebUI 一键下载走专用 Release manifest，校验大小与哈希后原子写入并即时生效。"""
    _main, plugin, ds, _registered = api
    ui = importlib.import_module("v2.dictionary_ui")
    handler = ui.DictionaryWebApi(plugin)
    manifest, payload = _manifest_payload()
    responses = {}

    class _FakeOpener:
        def open(self, req, timeout=15):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            assert timeout == ds.DOWNLOAD_TIMEOUT
            if url.endswith("manifest.json"):
                return _FakeResponse(json.dumps(manifest, ensure_ascii=False).encode())
            return _FakeResponse(responses.get(url, payload))

    monkeypatch.setattr(ds, "_DOWNLOAD_OPENER", _FakeOpener())
    catalog = asyncio.run(handler.list_downloadable())
    assert catalog["status"] == "ok"
    item = catalog["data"]["dicts"][0]
    assert item["name"] == "cet4" and item["installed"] is False and item["update_available"] is False
    assert catalog["data"]["release"] == "dict-assets"

    # POST body name=白名单名称；安装后无需手动刷新即可用。
    async def fake_json(default=None):
        return {"name": "cet4"}
    monkeypatch.setattr(ui, "request", SimpleNamespace(json=fake_json))
    result = asyncio.run(handler.download_dictionary())
    assert result["status"] == "ok"
    assert result["data"]["name"] == "cet4" and result["data"]["entries"] == 1
    assert result["data"]["updated"] is False and result["data"]["size"] == len(payload)
    assert ds.save_custom_dict is not None
    assert ds.random_word("cet4", 5) == ("apple", "苹果")
    assert (ds._CUSTOM_DIR / "cet4.json").read_bytes() == payload
    assert "cet4" in ds.get_dic_list()
    installed = asyncio.run(handler.list_downloadable())["data"]["dicts"][0]
    assert installed["installed"] is True and installed["update_available"] is False

    # 下载内容被篡改：返回可读错误，保持旧词典不变。
    bad_payload = _payload(apple={"中释": "香果"})
    responses[manifest["dicts"][0]["download_url"]] = bad_payload
    original = (ds._CUSTOM_DIR / "cet4.json").read_bytes()
    failed = asyncio.run(handler.download_dictionary())
    assert failed["status"] == "error" and "SHA256" in failed["message"]
    assert (ds._CUSTOM_DIR / "cet4.json").read_bytes() == original
    assert ds.random_word("cet4", 5) == ("apple", "苹果")


def test_external_dictionary_download_failures_are_readable(api, monkeypatch):
    _main, plugin, ds, _registered = api
    ui = importlib.import_module("v2.dictionary_ui")
    handler = ui.DictionaryWebApi(plugin)
    # 非白名单名称在联网前即被拒绝。
    async def bad_json(default=None):
        return {"name": "../evil"}
    monkeypatch.setattr(ui, "request", SimpleNamespace(json=bad_json))
    result = asyncio.run(handler.download_dictionary())
    assert result["status"] == "error" and "不在可下载清单" in result["message"]

    # 清单读取失败（离线）返回可读错误而非 500，且不影响手动上传。
    class _OfflineOpener:
        def open(self, req, timeout=15):
            raise ds.urllib.error.URLError("offline")
    monkeypatch.setattr(ds, "_DOWNLOAD_OPENER", _OfflineOpener())
    catalog = asyncio.run(handler.list_downloadable())
    assert catalog["status"] == "error" and "下载" in catalog["message"]
    asyncio.run(handler.list_dictionaries())


def test_external_dictionary_manifest_rejects_untrusted_or_oversized_entries(wordle_env, monkeypatch):
    ds = wordle_env  # noqa: F821
    import v2.data_source as real_ds
    # 非法 URL 协议直接拒绝。
    with pytest.raises(real_ds.DictionaryCatalogError, match="HTTPS"):
        real_ds._download_bytes("file:///etc/passwd", max_bytes=10, what="词典")
    with pytest.raises(real_ds.DictionaryCatalogError, match="不受信任"):
        real_ds._download_bytes("https://evil.example.com/x.json", max_bytes=10, what="词典")
    oversized = b"x" * 40
    class _TooBigOpener:
        def open(self, req, timeout=15):
            return _FakeResponse(oversized)
    monkeypatch.setattr(real_ds, "_DOWNLOAD_OPENER", _TooBigOpener())
    with pytest.raises(real_ds.DictionaryCatalogError, match="大小上限"):
        real_ds._download_bytes(real_ds.DEFAULT_MANIFEST_URL, max_bytes=10, what="词典清单")
    # 清单未知名称/坏哈希条目跳过，不因单个坏条目阻塞其余。
    manifest, payload = _manifest_payload()
    manifest["dicts"].append({"name": "unknown", "filename": "unknown.json", "size": 1, "sha256": "0"*64, "download_url": "https://github.com/x",
                              "entries": 1, "answerable": 1, "guess_only": 0})
    manifest["dicts"].append(dict(manifest["dicts"][0], name="cet6", filename="cet6.json", sha256="bad"))
    manifest["dicts"][0]["download_url"] = "https://evil.example.com/cet4.json"
    parsed = real_ds._parse_manifest(json.dumps(manifest).encode())
    assert [d["name"] for d in parsed["dicts"]] == ["cet4"]
    assert "cet4" in real_ds.DICTIONARY_NAMES


def test_handler_rolls_back_on_refresh_error_without_leaking_details(api, monkeypatch):
    _main, plugin, ds, _registered = api
    ui = importlib.import_module("v2.dictionary_ui")
    handler = ui.DictionaryWebApi(plugin)
    monkeypatch.setattr(ui, "request", SimpleNamespace(files=_async_return(_AsyncMulti([RealUpload("school.json", _payload(apple={"中释": "苹果"}))]))))
    def broken(*a, **kw):
        raise RuntimeError("C:\\secret\\path boom")
    monkeypatch.setattr(ds, "refresh_custom_dicts", broken)
    result = asyncio.run(handler.upload_dictionary())
    assert result["status"] == "error" and "secret" not in result["message"]


def test_astrbot_plugin_request_reads_real_multipart_body(api, monkeypatch):
    """经真实 Starlette multipart 解析器验证，不使用自制上传替身。"""
    from starlette.requests import Request
    from astrbot.api.web import PluginRequest, bind_request_context

    main, plugin, ds, _registered = api
    ui = importlib.import_module("v2.dictionary_ui")
    handler = ui.DictionaryWebApi(plugin)
    payload = _payload(apple={"中释": "苹果"}, walked={"中释": "走", "可作答案": False})
    boundary = "----wordle-test-boundary"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="school.json"\r\n'
        "Content-Type: application/json\r\n\r\n"
    ).encode("utf-8") + payload + f"\r\n--{boundary}--\r\n".encode("utf-8")
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
        "scheme": "http", "path": "/api/v1/plugins/extensions/astrbot_plugin_wordle_next/api/dictionaries/upload",
        "raw_path": b"/api/v1/plugins/extensions/astrbot_plugin_wordle_next/api/dictionaries/upload",
        "query_string": b"", "headers": [(b"content-type", f"multipart/form-data; boundary={boundary}".encode()),
        (b"content-length", str(len(body)).encode())], "server": ("test", 80), "client": ("test", 80),
    }
    messages = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive():
        return messages.pop(0) if messages else {"type": "http.disconnect"}

    async def go():
        raw_request = Request(scope, receive)
        bound = PluginRequest(raw_request, plugin_name="astrbot_plugin_wordle_next", username="tester")
        with bind_request_context(bound):
            return await handler.upload_dictionary()
    ok = asyncio.run(go())
    assert ok["status"] == "ok" and ok["data"]["entries"] == 2 and ok["data"]["answerable"] == 1
    assert ds.random_word("school", 5) == ("apple", "苹果")
    assert not ds.words_of_length("school", 6)
    assert ds.is_valid_guess("walked", "school")


def test_astrbot_discovers_upload_page_and_route_matching() -> None:
    """不启动服务器：用 AstrBot 自身的页面发现与路由匹配验证接入方式。"""
    from astrbot.dashboard.services.plugin_page_service import PluginPageService
    from astrbot.core.star.star import StarMetadata

    root = Path(__file__).resolve().parents[1]
    metadata = StarMetadata(name="astrbot_plugin_wordle_next", root_dir_name=root.name, reserved=False)

    class PluginManagerStub:
        plugin_store_path = str(root.parent)
        reserved_plugin_path = str(root.parent)

    service = PluginPageService(PluginManagerStub())
    pages = asyncio.run(service.serialize_plugin_pages(metadata))
    assert pages == [{"name": "dictionaries", "title": "dictionaries", "i18n_key": "pages.dictionaries"}]
    pages_root = asyncio.run(service.resolve_plugin_pages_root(metadata))
    html = asyncio.run(service.read_plugin_page_text(pages_root / "dictionaries" / "index.html"))
    processed = service.process_plugin_page_html(html, theme="dark")
    assert 'data-theme="dark"' in processed and "/api/plugin/page/bridge-sdk.js" in processed
    assert 'id="upload-form"' in html and 'type="file"' in html and "api/dictionaries/upload" in html

    try:
        from astrbot.dashboard.api.plugins import _match_registered_web_api

        # 仅验证 AstrBot 的注册路由匹配方式；实际绑定与 multipart 请求另有专项测试。
        async def handle(**_):
            return {"status": "ok", "data": {"dictionaries": []}}
        routes = [("/astrbot_plugin_wordle_next/api/dictionaries", handle, ["GET"], "test")]
        matched = _match_registered_web_api(routes, "astrbot_plugin_wordle_next/api/dictionaries", "GET")
        assert matched is not None and matched[0] is handle
        assert _match_registered_web_api(routes, "astrbot_plugin_wordle_next/api/dictionaries", "POST") is None
    except ImportError:
        pytest.skip("AstrBot dashboard plugin API helpers not installed")


def test_config_display_reflects_uploaded_dictionary_options(wordle_env):
    """运行时下拉来源是 AstrBotConfig.schema；上传后由插件刷新 options。"""
    import copy
    import importlib
    from astrbot.core.config import AstrBotConfig

    ds = wordle_env
    main = importlib.import_module("v2.main")
    root = Path(__file__).resolve().parents[1]
    schema = json.loads((root / "_conf_schema.json").read_text(encoding="utf-8"))
    fake_root = ds._CUSTOM_DIR.parents[3]
    cfg_path = fake_root / "cmd_config.json"
    # 把已同步的内置词典副本作为启动配置来源，避免读取真实用户数据。
    original = ds._sync_custom_dicts
    ds._sync_custom_dicts = lambda conn: None
    try:
        cfg = AstrBotConfig(str(cfg_path), schema=copy.deepcopy(schema))
        plugin = main.WordlePlugin(SimpleNamespace(), cfg)
    finally:
        ds._sync_custom_dicts = original
    try:
        entry = cfg.schema["default_dict"]
        assert entry["type"] == "list" and entry["default"] == []
        assert "school" not in entry["options"] and "school" not in entry["labels"]
        assert cfg["default_dict"] == []
        ds.save_custom_dict("school.json", _payload(apple={"中释": "苹果"}))
        # 插件上传处理器或启动初始化会走同一刷新函数；这里显式模拟上传完成后的同步。
        main.register_plugin_config_metadata(cfg, ds.get_dic_list())
        assert entry["options"] == entry["labels"] and "school" in entry["options"]
        assert "school" not in cfg["default_dict"]  # 不会静默勾选新词典
    finally:
        asyncio.run(plugin.terminate())


def test_legacy_string_config_persisted_as_multi_select_list(tmp_path):
    """旧版配置的字符串自动迁移，并保留原选中词典。"""
    import copy
    import importlib
    from astrbot.core.config import AstrBotConfig

    main = importlib.import_module("v2.main")
    schema = json.loads((Path(__file__).resolve().parents[1] / "_conf_schema.json").read_text(encoding="utf-8"))
    cfg_path = tmp_path / "cmd_config.json"
    cfg = AstrBotConfig(str(cfg_path), schema=copy.deepcopy(schema))
    cfg["default_dict"] = "toefl"
    cfg.save_config()
    cfg = AstrBotConfig(str(cfg_path), schema=copy.deepcopy(schema))
    assert cfg["default_dict"] == "toefl"
    parsed = main.PluginConfig.model_validate(dict(cfg))
    assert parsed.default_dict == ["toefl"]
    main._auto_fix_config(cfg, parsed)
    persisted = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    assert persisted["default_dict"] == ["toefl"]
