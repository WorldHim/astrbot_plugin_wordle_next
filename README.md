# Wordle 猜单词游戏 🎯

AstrBot 群聊多人 Wordle 插件，支持彩色图片棋盘反馈、每日挑战和词云统计。

## 本 Fork 的新增功能与改进

本 Fork 基于上游 [ColumbinaNeko/astrbot_plugin_wordle_beta](https://github.com/ColumbinaNeko/astrbot_plugin_wordle_beta) 的 `master`（v1.1.7）继续开发，由 **WorldHim** 维护。以下只列相对该基线在本 Fork 中实际完成的工作；原有的经典玩法、配色、每日挑战、词云等说明见下方章节。

### 玩法与自定义词典

- **直接猜词**：开局后在本会话直接发送一个与本局词长一致的纯英文单词即可猜测，不必加 `/guess` 或 @ 机器人，支持普通、每日挑战和 Absurdle 对局；大小写均可。斜杠命令仍按命令处理，含空格、标点、中文的消息及无对局、词长不符的消息不会触发猜测。裸词与 `/guess` 共用统一结算流程，反馈正常送达且不会重复触发默认 LLM 回复。
- **一词多释**：自定义词典的 `中释` 可为字符串或非空字符串数组。数组逐项去掉首尾空白、按原顺序去重，揭晓时用中文分号 `；` 连接；旧版单字符串和空释义仍然兼容。
- **可猜但不作答案**：自定义词条新增 `"可作答案": false`。这类词形可用于猜测，但不会进入经典随机抽题、每日挑战或 Absurdle 的候选答案池；省略该字段时默认可作答案，旧词典无需修改。
- **圆角棋盘与 QWERTY 反馈键盘**：棋盘由 `resources/board_template.png`（SVG 源文件 `resources/board_template.svg`）固定圆角模板渲染，圆角比例 `corner_radius_ratio` 默认 0.2、范围 0~0.5。棋盘图片下方附三行 26 字母键盘（不画 ENTER/退格）：未猜键为中性描边，已猜键按本局最高反馈（正确 > 包含 > 错误）着色且不会因后续灰色降级；提示图与词云不附键盘。
- **ECDICT 外置词典与专用 Release**：仓库不再内置 `wordle.db` 词条库或提交词典 JSON；`scripts/build_ecdict_dicts.py` 按 ECDICT 的 `zk/gk/ky/cet4/cet6/toefl/ielts/gre` 八个标签生成 8 份词典与 `manifest.json`。确定说明：它们只通过独立固定标签 `dict-assets` 的 GitHub Release 附件发布（附件仅 manifest 与 8 份词典，不随插件版本变化，由 `.github/workflows/publish-dicts.yml` 手动或修改生成器时发布；不承载插件源码归档）。`default_dict` 默认 `[]`，需先在 WebUI「词典管理」下载并勾选启用；也可手动下载附件上传或放入 `data/plugin_data/astrbot_plugin_wordle_next/custom_dict/`。WebUI 下载会校验大小和 SHA256，失败保留旧词典。
- **词典多选**：`default_dict` 配置改为可多选的下拉列表。勾选的词典同时限定默认 `/wordle`、每日挑战和 Absurdle 的答案池与可猜词形；仍可用 `/wordle -d <词典名>` 临时选择任意已加载词典，不受多选配置限制。升级时旧版单字符串配置会自动迁移为只含该词典的列表；仓库不再内置词典，旧内置名如未安装对应外置词典将不可用。
- **默认长度可多选随机**：`default_length` 改为可多选的下拉列表（默认 `[5]`）。经典 Wordle、每日挑战与 Absurdle 在未指定 `-l` 时，从已勾选且该长度有足够可作答案词的长度中等概率随机（普通与每日至少 1 个，Absurdle 至少 2 个）；不按词数加权。显式 `-l 长度` 固定指定长度，兼容旧版单个整数配置。没有可开局的已选长度时明确提示，不会静默改用未勾选长度。
- **WebUI 上传词典**：插件新增「词典管理」页面（`views/dictionaries`）。在 AstrBot 管理面板选择文件后，服务端按与本地文件相同的规则完整校验；通过后原子保存到 `data/plugin_data/astrbot_plugin_wordle_next/custom_dict/` 并立即刷新词典缓存，页面显示词条数、可作答案数与仅猜测形数。同名可在校验通过后替换，校验失败或写入失败不会破坏原词典；成功后新词典出现在配置下拉列表中。
- **WebUI 删除词典**：`views/dictionaries` 的「当前已加载词典」表中，每份已安装词典（手动上传的自定义词典与从 ECDICT Release 下载的词典）都有「删除」按钮。点击后出现页面内确认弹窗（写明词典名、词条数及影响范围）；取消不会发送请求。确认后服务端移除该词典的 JSON 文件、重建缓存与 SQLite 索引，并自动从运行中的启用列表与 `default_dict` 持久化配置中移除该词典；其它词典和对局不受影响。正在被进行中对局使用的词典（显式 `/wordle -d` 指定的词典，或每日挑战/Absurdle 开局时启用的词典集合）会阻止删除并提示受影响的对局数，需先完成对局或使用 `/stop_game`；不会自动停止对局。
- **WebUI 浏览与搜索词典**：`views/dictionaries` 新增「浏览与搜索词典」卡片，可选择已安装词典、按**英文单词或中文释义**关键词搜索（英文不区分大小写，支持子串；`%`、`_` 按字面量处理），并按长度（3～10，或不限）、类型（全部/可作答案/仅猜测形）筛选与分页（每页 20/50/100，默认 50）。支持**游戏同款三色反馈筛选**：选择具体长度后输入同长度的完整试填单词，每格方块默认灰色；点击方块循环切换 灰（字母不正确）→ 黄（字母正确但位置不对）→ 绿（位置正确）。反馈判定直接复用游戏引擎 `engine._pattern` 的两遍扫描规则，重复字母绿色优先、剩余副本才标黄，不会多标黄；服务端返回会给出与试填词所选反馈完全一致的候选词（如试填 `crane` 中选择「第 1 格 c 位置正确、第 3 格 a 位置正确」等），并可继续与中文/英文关键词、类型筛选叠加。填写不完整或非英文字母的试填词会在前端给出可读提示，不发请求；切换长度会重置反馈；旧请求的迟到响应会被丢弃，不会覆盖最新筛选结果。

### 修复与稳定性

- **自定义词典严格校验**：按文件整体校验，重复 JSON 键、非法字段或词条、大小写冲突文件名等情况会记录具体原因并整份跳过，不阻止其它词典加载；避免重复键被静默覆盖，以及坏文件阻塞启动或旧数据残留。
- **启动/重载时重新同步**：插件启动或重载会重新读取自定义词典目录并整体替换缓存；修改、删除或失效的词典按最新目录状态生效，不残留旧内容。通过 WebUI 上传成功会立即刷新；直接改目录里的文件仍需重启或重载插件。
- **按对局范围校验猜词**：普通局识别本局所选已安装词典及系统拼写表中的词形；每日挑战和 Absurdle 识别配置中勾选词典集合内的词形。仅猜测词形只在可猜校验中放行，不会变成随机答案；仓库不自带任何默认词库。

### 工程质量、文档与维护

- **共享猜词流程**：抽取纯文本输入分类规则和统一的 `_submit_guess` 提交流程，`/guess` 与直接猜词共用校验、计时与结算，避免不同入口行为分叉。
- **隔离测试与回归覆盖**：测试使用临时空 SQLite 和独立插件数据目录，不依赖仓库内置词库；覆盖显式猜词、开局后直接猜词、各模式监听与猜词限制、自定义词典多释义、仅猜测形、损坏文件处理、多选词典作用域、WebUI 上传/下载/删除校验与失败回滚、删除在用保护与启用配置清理、浏览搜索与三色反馈语义（含重复字母）、圆角键盘渲染，以及结果交付且不触发默认回复等路径。全部测试可离线运行，下载路径使用模拟网络响应。
- **文档与发布维护**：补充[自定义词典说明](docs/custom_dict.md)（语法、校验提示、WebUI 上传与重载方式）、[词表复现说明](examples/custom_dict/README.md) 和 [更新日志](CHANGELOG.md)；当前版本为 `3.1.0`，在元数据作者信息中补充 `WorldHim`。

![玩法示例](https://raw.githubusercontent.com/ColumbinaNeko/astrbot_plugin_wordle_beta/master/example.jpg)

## 玩法

开局后直接发送本局长度的英文单词即可猜词，也可以继续用 `/guess <单词>`。`/hint` 获取提示，其余规则各自有别。

### 经典 Wordle 模式

每次猜测以图片反馈，颜色与经典 Wordle 一致（绿=位置正确 / 黄=字母存在 / 灰=不存在），每日模式改用青蓝/珊瑚配色。

- **外置词典**：不再内置 CET4、CET6、TOEFL、IELTS 等词库；请在「词典管理」安装 ECDICT 外置词典或上传自定义词典
  - 推荐在 AstrBot 管理面板打开本插件的「词典管理」页面，选择 `.json` 文件上传；校验通过后自动保存并立即生效。也可以直接把 UTF-8 JSON 文件放到插件数据目录的 `data/plugin_data/astrbot_plugin_wordle_next/custom_dict/`，文件名即词典名（英文字母和数字），随后重启或重载插件：
    ```json
    {
      "apple": {"中释": "苹果"},
      "bank": {"中释": ["n. 银行；库", "n. 岸；堤"]},
      "walked": {"中释": "walk 的过去式和过去分词", "可作答案": false}
    }
    ```
  - `中释` 可以省略、写一个字符串，或写多个释义的非空字符串数组（按顺序用 `；` 连接展示）。`可作答案: false` 的词形可以猜，但不会作为答案被抽出；省略时默认可作答案。
  - 用 `/wordle -d <文件名>` 调用；完整语法、校验提示、WebUI 上传/删除/浏览搜索方式和重载说明见 [自定义词典说明](docs/custom_dict.md)。
- **半程援助**：猜测到一定程度未定位到任何正确字母时，`/hint` 可随机亮出一个该位置的正确字母
- **每日挑战**：每天每用户以 `/dailyword` 限玩一次（默认 UTC+8 凌晨 4:00 刷新）；未传 `-l` 时也从配置中勾选且可开局的长度随机

### 直接猜词

- 开局后，本会话（群聊或私聊）的消息去掉首尾空白，如果**恰好是一个英文单词**且长度等于本局词长，就提交为猜测，不必 @ 机器人或加 `/`。例如 5 字母局里发送 `apple` 即可；`APPLE` 同样有效。
- 斜杠开头的内容仍按命令处理：`/hint`、`/guess apple`、`/wordle help` 不会被当作裸词猜测；未知斜杠文本也不会降级成猜测。含空格、标点或中文的聊天消息会被忽略。
- 没有进行中的本会话对局、词长不符时保持安静。重复词、不合法拼写会在有对局时反馈。不同群聊或私聊的对局互不干扰。

### Absurdle 对抗模式

不预设答案，每次猜测后保留对玩家最不利的候选子集，直到把候选集逼成 `{你的猜测}` 才算获胜。

- **难度**：`easy|normal|hard`（默认 `normal`）
- **候选词池**：合并配置中勾选词典（不限定 `-d` 的默认 Wordle 同样使用该集合）中该长度的**可作答案**单词（小写去重；排除自定义的仅猜测词形）
- **滑动窗口**：棋盘固定显示 `长度+1` 行，超出后滚动展示最近行
- **公共字母提示**：`/hint` 亮出所有候选在相同位置上的唯一字母

## 指令列表

参数可组合使用，如 `/wordle -l 6 -d TOEFL`。


| 主指令            | 别名      | 子指令/参数    | 说明            | 例子                  |
|----------------|---------|-----------|---------------|---------------------|
| `/wordle`      | 猜词、wd   | （无）       | 快速来一局         | `/wordle`           |
|                |         | `-l <长度>` | 可选，默认 5       | `/wordle -l 6`      |
|                |         | `-d <词典>` | 可选，默认使用配置勾选的全部词典 | `/wordle -d TOEFL`  |
| `/wordle help` | —       | —         | （独立）输出帮助      | `/wordle help`      |
| `/absurdle`    | wd_a    | （无）       | 对抗式无限猜词       | `/absurdle`         |
|                |         | `-l <长度>` | 可选，未指定时从勾选长度随机 | `/absurdle -l 6`    |
|                |         | `-s <难度>` | 可选，默认`normal` | `/absurdle -s hard` |
| `/dailyword`   | 今日词汇、dw | （无）       | 每日挑战，每人每天一次   | `/dailyword`        |
|                |         | `reset`   | （管理）重置今日进度    | `/dailyword reset`  |
| `/guess`       | g       | `<单词>`    | 提交猜测；也可直接发送英文词 | `/guess apple`      |
| `/hint`        | —       | —         | 获取棋盘提示        | `/hint`             |
| `/stop_game`   | —       | —         | （管理）强制结束      | `/stop_game`        |
| `/wordcloud`   | 词云、wc   | —         | 生成词云图         | `/wordcloud`        |

## 配置

插件通过 `_conf_schema.json` 声明配置项，可在 AstrBot 管理面板可视化调整：


| 配置项                   | 类型     | 默认值  | 说明              |
|-----------------------|--------|------|-----------------|
| `timeout`             | int    | 300  | 普通局无操作超时秒数      |
| `default_length`      | list<int> | `[5]` | 启用长度（可多选）；未指定 `-l` 时三种模式从可用勾选长度等概率随机，旧版整数自动迁移 |
| `default_dict`        | list<string> | `[]` | 启用词典（可多选，需先安装外置词典后勾选）；同时限定默认普通局、每日挑战与 Absurdle。旧版字符串配置自动迁移 |
| `max_length`          | int    | 8    | 单词最大长度（6~10）    |
| `daily_reset_hour`    | int    | 4    | 每日挑战重置时间（UTC+8） |
| `wordcloud_max_words` | int    | 50   | 词云最大单词数         |
| `hint_forced_ratio`   | float  | 0.5  | 半程援助触发阈值        |
| `color_scheme`        | object | 内置三套 | 三模式配色（正确/包含/错误）；`corner_radius_ratio` 圆角比例默认 0.2，范围 0~0.5 |

## 依赖

- `numpy >= 1.20` — 词云数组运算
- `Pillow >= 10.0.0` — 图片渲染
- `pydantic >= 2.0` — 数据模型校验
- `pyspellchecker >= 0.8.0` — 拼写校验
- `wordcloud >= 1.9` — 词云生成

## 技术说明

- 拼写校验基于 pyspellchecker 的 `en` 语料库（约 49K 词），词云以 Twitter Logo 为遮罩
- 词典全部来自官方插件数据目录 `data/plugin_data/astrbot_plugin_wordle_next/custom_dict/`（与 AstrBot `StarTools.get_data_dir()` 约定一致；运行时在该目录按需建空 SQLite `wordle.db` 与 `wordle_stats.json`，仓库不分发词条库）。从 v3.0.0 的旧 `wordle_data/` 升级时，首次启动会把自定义词典与词云统计复制到新目录（不覆盖已有新数据、不复制可重建的 `wordle.db`），旧目录保留供降级 v2，确认迁移成功后可在新目录数据正常时手动删除旧目录。自定义词典在插件启动或重载时扫描替换，**直接修改文件后需重启或重载插件**；通过 WebUI 上传或下载成功立即刷新缓存。WebUI 页面使用 AstrBot 插件页面桥接，需要 AstrBot 4.29 或更新版本
- 跨词典随机抽词按单词去重，保证抽中概率均等

## ECDICT 外置词典（专用 Release）

Wordle v3 不再随仓库分发任何词典数据。8 份 ECDICT 标签词典（`zk` 中考、`gk` 高考、`ky` 考研、`cet4`、`cet6`、`toefl`、`ielts`、`gre`）与 `manifest.json` 只放在专用 GitHub Release：固定 tag 为 `dict-assets`（Attachment 地址 `https://github.com/WorldHim/astrbot_plugin_wordle_next/releases/download/dict-assets/`）。该 Release 专门存放词典资源，不承载插件版本源码归档或版本说明。

1. 打开本插件「词典管理」页面，在「ECDICT 外置词典」列表中点击「下载并安装」或「更新」；插件会读取 `manifest.json`、校验文件大小与 SHA256、原子写入 `data/plugin_data/astrbot_plugin_wordle_next/custom_dict/` 并立即载入。
2. 打开插件配置页，在 `default_dict` 多选下拉中勾选刚安装的词典并保存；或临时使用 `/wordle -d cet4 -l 5`。
3. 离线或无法访问 GitHub 时，可在浏览器打开 [该 Release 页面](https://github.com/WorldHim/astrbot_plugin_wordle_next/releases/tag/dict-assets) 手动下载 `<词典名>.json`，用「词典管理」上传，或放到 `data/plugin_data/astrbot_plugin_wordle_next/custom_dict/` 后重启/重载插件。
4. 需要移除时，在「词典管理 → 当前已加载词典」点击对应「删除」并确认；删除后该词典从未安装列表/启用配置移除，ECDICT 清单中恢复为「未安装」，可再次下载。进行中的对局正在使用该词典时会阻止删除并提示先结束对局或 `/stop_game`。

生成器与 ECDICT 来源快照、许可、统计、分类规则与局限见[词表说明](examples/custom_dict/README.md)；在本地从 CSV 重建全部 8 份词典的命令为 `python scripts/build_ecdict_dicts.py --input ecdict.csv --out-dir dist/dicts`。原始 CSV、生成的 JSON 和词典库均不提交仓库。

## 测试

测试使用临时空 SQLite 与隔离插件数据目录，不会改动用户词典数据。安装好 AstrBot 和 `requirements.txt` 的依赖后，在仓库根目录运行：

```bash
python -m pytest tests/ --ignore=tests/_scratch -q
```

词表生成器只需要 Python 标准库；重新生成它需自行下载并校验对应的 ECDICT `ecdict.csv` 快照，原始 CSV 不随仓库分发。

## 更新日志与版本标签

版本更新记录见 [CHANGELOG.md](CHANGELOG.md)。每个新版本提交并验证后在本地打注解标签 `v<metadata.yaml 版本>`（当前为 `v3.1.0`）；标签提交前需核对 `metadata.yaml`、CHANGELOG 与标签一致。本次 `v3.1.0` 已随 `v3` 分支推送远端并推送注解标签。

## 致谢

词库与棋盘卡片风格参考 [nonebot-plugin-wordle](https://github.com/noneplugin/nonebot-plugin-wordle) 项目。

## 许可证

MIT
