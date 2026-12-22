# Wordle 猜单词游戏 🎯

AstrBot 群聊多人 Wordle 插件，支持彩色图片棋盘反馈、每日挑战和词云统计。

## 本 Fork 的新增功能与改进

本 Fork 基于上游 [ColumbinaNeko/astrbot_plugin_wordle_beta](https://github.com/ColumbinaNeko/astrbot_plugin_wordle_beta) 的 `master`（v1.1.7）继续开发，由 **WorldHim** 维护。以下只列相对该基线在本 Fork 中实际完成的工作；原有的经典玩法、配色、每日挑战、词云等说明见下方章节。

### 玩法与自定义词典

- **直接猜词**：开局后在本会话直接发送一个与本局词长一致的纯英文单词即可猜测，不必加 `/guess` 或 @ 机器人，支持普通、每日挑战和 Absurdle 对局；大小写均可。斜杠命令仍按命令处理，含空格、标点、中文的消息及无对局、词长不符的消息不会触发猜测。裸词与 `/guess` 共用统一结算流程，反馈正常送达且不会重复触发默认 LLM 回复。
- **一词多释**：自定义词典的 `中释` 可为字符串或非空字符串数组。数组逐项去掉首尾空白、按原顺序去重，揭晓时用中文分号 `；` 连接；旧版单字符串和空释义仍然兼容。
- **可猜但不作答案**：自定义词条新增 `"可作答案": false`。这类词形可用于猜测，但不会进入经典随机抽题、每日挑战或 Absurdle 的候选答案池；省略该字段时默认可作答案，旧词典无需修改。
- **可选高中英语词表**：提供 [gaokao3500 词表](examples/custom_dict/README.md) 及可复现的 [生成脚本](scripts/build_gaokao_dict.py)，依据开放词库 ECDICT 的 `gk` 标签整理。词表不内置、不改变默认词典，也明确不是官方 3500 词定稿；规则变形中仅可猜测的词形以 `"可作答案": false` 标记，不规则变形和有独立常用词义的规则变形保留为答案，每个例外在生成器中登记理由。来源快照、许可、统计和局限见[词表说明](examples/custom_dict/README.md)。
- **词典多选**：`default_dict` 配置改为可多选的下拉列表。勾选的词典同时限定默认 `/wordle`、每日挑战和 Absurdle 的答案池与可猜词形；仍可用 `/wordle -d <词典名>` 临时选择任意已加载词典，不受多选配置限制。升级时旧版单字符串配置会自动迁移为只含该词典的列表。
- **默认长度可多选随机**：`default_length` 改为可多选的下拉列表（默认 `[5]`）。经典 Wordle、每日挑战与 Absurdle 在未指定 `-l` 时，从已勾选且该长度有足够可作答案词的长度中等概率随机（普通与每日至少 1 个，Absurdle 至少 2 个）；不按词数加权。显式 `-l 长度` 固定指定长度，兼容旧版单个整数配置。没有可开局的已选长度时明确提示，不会静默改用未勾选长度。
- **WebUI 上传词典**：插件新增「词典管理」页面（`views/dictionaries`）。在 AstrBot 管理面板选择文件后，服务端按与本地文件相同的规则完整校验；通过后原子保存到 `wordle_data/custom_dict/` 并立即刷新词典缓存，页面显示词条数、可作答案数与仅猜测形数。同名可在校验通过后替换，校验失败或写入失败不会破坏原词典；成功后新词典出现在配置下拉列表中。

### 修复与稳定性

- **自定义词典严格校验**：按文件整体校验，重复 JSON 键、非法字段或词条、与内置词典同名等情况会记录具体原因并整份跳过，不阻止其它词典加载；避免重复键被静默覆盖，以及坏文件阻塞启动或旧数据残留。
- **启动/重载时重新同步**：插件启动或重载会重新读取自定义词典目录并整体替换缓存；修改、删除或失效的词典按最新目录状态生效，不残留旧内容。通过 WebUI 上传成功会立即刷新；直接改目录里的文件仍需重启或重载插件。
- **按对局范围校验猜词**：普通局识别本局所选词典（内置或自定义）及系统拼写表中的词形；每日挑战和 Absurdle 识别配置中勾选词典集合内的词形。仅猜测词形只在可猜校验中放行，不会变成随机答案；默认配置和内置词库不受影响。

### 工程质量、文档与维护

- **共享猜词流程**：抽取纯文本输入分类规则和统一的 `_submit_guess` 提交流程，`/guess` 与直接猜词共用校验、计时与结算，避免不同入口行为分叉。
- **隔离测试与回归覆盖**：测试使用临时 SQLite 副本和独立插件数据目录，不写入内置词库；覆盖显式猜词、开局后直接猜词、各模式监听与猜词限制、自定义词典多释义、仅猜测形、损坏文件处理、多选词典作用域、WebUI 上传校验与失败回滚，以及结果交付且不触发默认回复等路径。八套测试均可离线运行。
- **文档与发布维护**：补充[自定义词典说明](docs/custom_dict.md)（语法、校验提示、WebUI 上传与重载方式）、[词表复现说明](examples/custom_dict/README.md) 和 [更新日志](CHANGELOG.md)；当前版本为 `2.2.0`，在元数据作者信息中补充 `WorldHim`。

![玩法示例](https://raw.githubusercontent.com/ColumbinaNeko/astrbot_plugin_wordle_beta/master/example.jpg)

## 玩法

开局后直接发送本局长度的英文单词即可猜词，也可以继续用 `/guess <单词>`。`/hint` 获取提示，其余规则各自有别。

### 经典 Wordle 模式

每次猜测以图片反馈，颜色与经典 Wordle 一致（绿=位置正确 / 黄=字母存在 / 灰=不存在），每日模式改用青蓝/珊瑚配色。

- **自定义词典**：内置 CET4、CET6、TOEFL、IELTS 等词典，也支持外部自定义
  - 推荐在 AstrBot 管理面板打开本插件的「词典管理」页面，选择 `.json` 文件上传；校验通过后自动保存并立即生效。也可以直接把 UTF-8 JSON 文件放到插件数据目录的 `wordle_data/custom_dict/`，文件名即词典名（英文字母和数字），随后重启或重载插件：
    ```json
    {
      "apple": {"中释": "苹果"},
      "bank": {"中释": ["n. 银行；库", "n. 岸；堤"]},
      "walked": {"中释": "walk 的过去式和过去分词", "可作答案": false}
    }
    ```
  - `中释` 可以省略、写一个字符串，或写多个释义的非空字符串数组（按顺序用 `；` 连接展示）。`可作答案: false` 的词形可以猜，但不会作为答案被抽出；省略时默认可作答案。
  - 用 `/wordle -d <文件名>` 调用；完整语法、校验提示、WebUI 上传方式和重载说明见 [自定义词典说明](docs/custom_dict.md)。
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
| `default_dict`        | list<string> | `["CET4"]` | 启用词典（可多选）；同时限定默认普通局、每日挑战与 Absurdle。旧版字符串配置自动迁移 |
| `max_length`          | int    | 8    | 单词最大长度（6~10）    |
| `daily_reset_hour`    | int    | 4    | 每日挑战重置时间（UTC+8） |
| `wordcloud_max_words` | int    | 50   | 词云最大单词数         |
| `hint_forced_ratio`   | float  | 0.5  | 半程援助触发阈值        |
| `color_scheme`        | object | 内置三套 | 三模式配色（正确/包含/错误） |

## 依赖

- `numpy >= 1.20` — 词云数组运算
- `Pillow >= 10.0.0` — 图片渲染
- `pydantic >= 2.0` — 数据模型校验
- `pyspellchecker >= 0.8.0` — 拼写校验
- `wordcloud >= 1.9` — 词云生成

## 技术说明

- 拼写校验基于 pyspellchecker 的 `en` 语料库（约 49K 词），词云以 Twitter Logo 为遮罩
- 词典数据存于 SQLite。自定义词典在插件启动或重载时扫描替换，**直接修改文件后需重启或重载插件**；通过 WebUI 上传成功则自动刷新缓存。WebUI 页面使用 AstrBot 插件页面桥接，需要 AstrBot 4.29 或更新版本
- 跨词典随机抽词按单词去重，保证抽中概率均等

## 高中英语词表（可选）

[gaokao3500 自定义词典](examples/custom_dict/gaokao3500.json) 依据 MIT 许可的开放词库 ECDICT 的 `gk` 高考标签整理，**不是教育主管部门发布的官方完整 3500 词名单**。它不内置在插件里，也不改变默认词典或默认词长；需要时可在「词典管理」页面直接上传 [gaokao3500.json](examples/custom_dict/gaokao3500.json)（约 0.9 MB，低于 2 MB 上限），或复制到插件数据目录的 `wordle_data/custom_dict/` 并重启或重载插件，再用 `/wordle -d gaokao3500 -l 5` 开局，或在配置中勾选后用于默认对局。词表只收 3～10 字母的单词，默认 `max_length=8` 时可选 3～8 字母；实际答案数量、长度分布、分类规则、来源和局限见[词表说明](examples/custom_dict/README.md)。生成器与来源许可见 [scripts/build_gaokao_dict.py](scripts/build_gaokao_dict.py)、[ECDICT-LICENSE.txt](examples/custom_dict/ECDICT-LICENSE.txt)。

## 测试

测试使用临时 SQLite 副本与隔离插件数据目录，不会改动内置词库。安装好 AstrBot 和 `requirements.txt` 的依赖后，在仓库根目录运行：

```bash
python -m pytest tests/test_input_rules.py tests/test_guess_commands.py tests/test_guess_entries.py tests/test_guess_policy.py tests/test_length_policy.py tests/test_pipeline_order.py tests/test_custom_dict.py tests/test_gaokao_dict.py tests/test_dictionary_ui.py -q
```

词表生成器只需要 Python 标准库；重新生成它还需自行下载并校验对应的 ECDICT `ecdict.csv` 快照，原始 CSV 不随仓库分发。命令见[词表说明](examples/custom_dict/README.md)。

## 更新日志与版本标签

版本更新记录见 [CHANGELOG.md](CHANGELOG.md)。每个新版本提交并验证后，在本地打注解标签 `v<metadata.yaml 版本>`（当前为 `v2.2.0`）；标签提交前需核对 `metadata.yaml`、CHANGELOG 与标签一致，不自动推送远端。

## 致谢

词库与棋盘卡片风格参考 [nonebot-plugin-wordle](https://github.com/noneplugin/nonebot-plugin-wordle) 项目。

## 许可证

MIT
