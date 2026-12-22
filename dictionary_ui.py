"""插件 WebUI 的词典管理页面接口与配置选项同步。"""

from __future__ import annotations

from collections.abc import Iterable

from astrbot.api import logger
from astrbot.api.web import request

from .data_source import (
    MAX_UPLOAD_BYTES,
    DictionaryCatalogError,
    DictionaryDeleteError,
    DictionaryDownloadError,
    DictionarySearchError,
    DictionaryValidationError,
    delete_custom_dict,
    dictionary_catalog_status,
    download_catalog_dictionary,
    get_dic_list,
    get_dictionary_catalog,
    save_custom_dict,
    search_dictionary_entries,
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

    async def search_dictionary(self, **_kwargs) -> dict:
        """按词典浏览/搜索词条，支持中英文关键词与游戏三色反馈。"""
        try:
            body = await request.json(default={})
            if not isinstance(body, dict):
                return {"status": "error", "message": "请求格式无效"}
            result = search_dictionary_entries(
                body.get("dictionary", ""),
                query=body.get("q", ""),
                length=body.get("length", None),
                kind=body.get("kind", "all"),
                pattern=body.get("pattern", None),
                page=body.get("page", 1),
                page_size=body.get("page_size", 50),
            )
            return {"status": "ok", "data": result}
        except DictionarySearchError as exc:
            return {"status": "error", "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 - 避免把底层路径或堆栈回传给浏览器
            logger.error("Wordle WebUI 搜索词典失败: %s", exc, exc_info=True)
            return {"status": "error", "message": "搜索词典失败，请查看插件日志"}

    async def delete_dictionary(self, **_kwargs) -> dict:
        """删除已安装词典，并在删除成功后清理运行态与持久化启用选择。"""
        try:
            body = await request.json(default={})
            if not isinstance(body, dict):
                return {"status": "error", "message": "请求格式无效"}
            name = body.get("name")
            if not isinstance(name, str) or not name.strip():
                return {"status": "error", "message": "请提供要删除的词典名称"}
            name = name.strip()
            in_use = getattr(self.plugin, "dictionaries_in_use", lambda: set())()
            if name.casefold() in in_use:
                affected = sum(
                    1 for info in getattr(self.plugin, "_games", {}).values()
                    if any(
                        isinstance(n, str) and n.casefold() == name.casefold()
                        for n in getattr(info, "dictionary_names", self.plugin._enabled_dicts)
                    )
                )
                return {
                    "status": "error",
                    "message": (
                        f"词典「{name}」正在被 {affected} 场进行中的对局使用，"
                        "请先结束对局或使用 /stop_game 后再删除。"
                    ),
                }
            result = delete_custom_dict(name)
            deleted = result["name"]
            config_saved = True
            warning = ""
            enabled = getattr(self.plugin, "_enabled_dicts", [])
            if isinstance(enabled, list):
                kept = [d for d in enabled if not (isinstance(d, str) and d.casefold() == deleted.casefold())]
                if len(kept) != len(enabled):
                    self.plugin._enabled_dicts = kept
            config = getattr(self.plugin, "config", None)
            try:
                selected = config.get("default_dict", []) if hasattr(config, "get") else []
                if isinstance(selected, str):
                    selected = [selected]
                if isinstance(selected, list):
                    filtered = [d for d in selected if not (isinstance(d, str) and d.casefold() == deleted.casefold())]
                    if len(filtered) != len(selected):
                        config["default_dict"] = filtered
                        save_config = getattr(config, "save_config", None)
                        if callable(save_config):
                            try:
                                save_config(replace_config={"default_dict": filtered})
                            except Exception:
                                config["default_dict"] = selected
                                raise
                        else:
                            config_saved = False
                            warning = "词典已删除，但当前配置对象不支持写盘，请在插件配置中手动取消勾选。"
            except Exception:  # noqa: BLE001 - 删除已成功，配置保存失败只提示
                logger.warning("Wordle 删除词典 %s 后保存启用配置失败", deleted, exc_info=True)
                config_saved = False
                warning = "词典已删除，但启用配置写盘失败，请刷新配置页并手动取消勾选。"
            register_plugin_config_metadata(config, get_dic_list())
            logger.info("Wordle WebUI 删除词典 %s（%s 条词条）", deleted, result["entries"])
            return {
                "status": "ok",
                "data": {**result, "config_saved": config_saved, "warning": warning},
            }
        except DictionaryDeleteError as exc:
            return {"status": "error", "message": str(exc)}
        except Exception as exc:  # noqa: BLE001 - 避免把底层路径或堆栈回传给浏览器
            logger.error("Wordle WebUI 删除词典失败: %s", exc, exc_info=True)
            return {"status": "error", "message": "删除词典失败，请查看插件日志"}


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
        (f"{ROUTE_PREFIX}/dictionaries/search", api.search_dictionary, ["POST"], "浏览搜索已安装词典（中英文与反馈模式）"),
        (f"{ROUTE_PREFIX}/dictionaries/delete", api.delete_dictionary, ["POST"], "删除已安装词典"),
    ]:
        try:
            register(route, handler, methods, desc)
        except Exception:
            # AstrBot reload 后旧的 plugin context 可能仍保留处理器；更新失败不能阻止插件加载。
            logger.warning("Wordle WebUI 词典 API 注册失败（可能已注册）：%s", route, exc_info=True)
