"""插件 WebUI 的词典管理页面接口与配置选项同步。"""

from __future__ import annotations

from collections.abc import Iterable

from astrbot.api import logger
from astrbot.api.web import request

from .data_source import (
    MAX_UPLOAD_BYTES,
    DictionaryCatalogError,
    DictionaryDownloadError,
    DictionaryValidationError,
    dictionary_catalog_status,
    download_catalog_dictionary,
    get_dic_list,
    get_dictionary_catalog,
    save_custom_dict,
)

# AstrBot 的插件扩展路径首段是插件名；页面 bridge 会自动加上插件名与 /api/v1 前缀。
PLUGIN_NAME = "astrbot_plugin_wordle_next"
ROUTE_PREFIX = f"/{PLUGIN_NAME}/api"


def register_plugin_config_metadata(config, dictionary_names: Iterable[str]) -> None:
    """刷新本插件 WebUI 配置的词典下拉 options；只改运行中 schema，不写磁盘。"""
    schema = getattr(config, "schema", None)
    if not isinstance(schema, dict):
        return
    entry = schema.get("default_dict")
    if not isinstance(entry, dict):
        return
    options = list(dict.fromkeys(str(name) for name in dictionary_names))
    # 当前选择必须仍在 options 中，否则 AstrBot 的下拉无法显示已保存的旧值。
    selected = config.get("default_dict", [])
    if isinstance(selected, str):
        selected = [selected]
    for name in selected if isinstance(selected, list) else []:
        if isinstance(name, str) and name not in options:
            options.append(name)
    entry["options"] = options
    if "labels" in entry:
        entry["labels"] = list(options)


class DictionaryWebApi:
    """只操作运行时的自定义词典目录；不接收客户端路径。"""

    def __init__(self, plugin):
        self.plugin = plugin

    async def list_dictionaries(self, **_kwargs) -> dict:
        try:
            return {
                "status": "ok",
                "data": {
                    "dictionaries": get_dictionary_catalog(),
                    "selected": list(self.plugin._enabled_dicts),
                },
            }
        except Exception as exc:  # noqa: BLE001 - 页面需要可读错误，不泄露路径
            logger.warning("Wordle 读取词典清单失败: %s", exc)
            return {"status": "error", "message": "读取词典清单失败，请查看插件日志"}

    async def upload_dictionary(self, **_kwargs) -> dict:
        try:
            uploads = (await request.files()).getlist("file")
            if len(uploads) != 1:
                return {"status": "error", "message": "请在文件输入框中选择一个 .json 词典文件"}
            upload = uploads[0]
            raw = await upload.read(MAX_UPLOAD_BYTES + 1)
            if len(raw) > MAX_UPLOAD_BYTES:
                raise DictionaryValidationError(
                    f"文件超过 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB 上限"
                )
            result = save_custom_dict(upload.filename or "", raw)
            register_plugin_config_metadata(self.plugin.config, get_dic_list())
            logger.info(
                "Wordle WebUI 保存自定义词典 %s（%s 条词条%s）",
                result["name"], result["entries"], "，已替换旧版" if result["replaced"] else "",
            )
            return {"status": "ok", "data": result}
        except DictionaryValidationError as exc:
            return {"status": "error", "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 - 避免把底层路径或堆栈回传给浏览器
            logger.error("Wordle WebUI 词典上传失败: %s", exc, exc_info=True)
            return {"status": "error", "message": "保存词典失败，请查看插件日志"}

    async def list_downloadable(self, **_kwargs) -> dict:
        """读取专用 Release 的 manifest 并返回每个词典的本地安装状态。"""
        try:
            return {"status": "ok", "data": dictionary_catalog_status()}
        except DictionaryCatalogError as exc:
            logger.warning("Wordle WebUI 读取外置词典清单失败: %s", exc)
            return {"status": "error", "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 - 页面需要可读错误，不泄露堆栈
            logger.warning("Wordle WebUI 读取外置词典清单失败: %s", exc)
            return {"status": "error", "message": "读取外置词典清单失败，请稍后重试或查看插件日志"}

    async def download_dictionary(self, **_kwargs) -> dict:
        """按清单中的白名单名称下载并校验安装；失败保留旧词典。"""
        try:
            body = await request.json(default={})
            name = body.get("name") if isinstance(body, dict) else None
            if not isinstance(name, str) or not name.strip():
                return {"status": "error", "message": "请提供要下载的词典名称"}
            result = download_catalog_dictionary(name.strip())
            register_plugin_config_metadata(self.plugin.config, get_dic_list())
            logger.info(
                "Wordle WebUI 下载外置词典 %s（%s 条词条%s）",
                result["name"], result["entries"], "，已更新" if result.get("updated") else "",
            )
            return {"status": "ok", "data": result}
        except (DictionaryCatalogError, DictionaryDownloadError, DictionaryValidationError) as exc:
            return {"status": "error", "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 - 避免把底层路径或堆栈回传给浏览器
            logger.error("Wordle WebUI 下载外置词典失败: %s", exc, exc_info=True)
            return {"status": "error", "message": "下载外置词典失败，请查看插件日志"}


def register_dictionary_web_apis(context, plugin) -> None:
    """由 WordlePlugin.__init__ 调用；测试替身没有该能力时安全跳过。"""
    register = getattr(context, "register_web_api", None)
    if not callable(register):
        return
    api = DictionaryWebApi(plugin)
    for route, handler, methods, desc in [
        (f"{ROUTE_PREFIX}/dictionaries", api.list_dictionaries, ["GET"], "列出可用词典"),
        (f"{ROUTE_PREFIX}/dictionaries/upload", api.upload_dictionary, ["POST"], "上传并校验自定义词典"),
        (f"{ROUTE_PREFIX}/dictionaries/catalog", api.list_downloadable, ["GET"], "列出专用 Release 可下载词典"),
        (f"{ROUTE_PREFIX}/dictionaries/download", api.download_dictionary, ["POST"], "下载并安装外置词典"),
    ]:
        try:
            register(route, handler, methods, desc)
        except Exception:
            # AstrBot reload 后旧的 plugin context 可能仍保留处理器；更新失败不能阻止插件加载。
            logger.warning("Wordle WebUI 词典 API 注册失败（可能已注册）：%s", route, exc_info=True)
