# Wordle 猜单词游戏 🎯

AstrBot 群聊多人 Wordle 插件，支持彩色图片棋盘反馈、每日挑战和词云统计。

![玩法示例](https://raw.githubusercontent.com/ColumbinaNeko/astrbot_plugin_wordle_beta/master/example.jpg)

## 玩法

开局后直接发送本局长度的英文单词即可猜词，也可以继续用 `/guess <单词>`。`/hint` 获取提示，其余规则各自有别。

### 经典 Wordle 模式

每次猜测以图片反馈，颜色与经典 Wordle 一致（绿=位置正确 / 黄=字母存在 / 灰=不存在），每日模式改用青蓝/珊瑚配色。

- **自定义词典**：内置 CET4、CET6、TOEFL、IELTS 等词典，也支持外部自定义
  - 在插件数据目录的 `wordle_data/custom_dict/` 放入 UTF-8 JSON 文件，文件名即词典名（英文字母和数字），启动或重载插件后生效：
    ```json
    {
      "apple": {"中释": "苹果"},
      "bank": {"中释": ["n. 银行；库", "n. 岸；堤"]},
      "walked": {"中释": "walk 的过去式和过去分词", "可作答案": false}
    }
    ```
  - `中释` 可以省略、写一个字符串，或写多个释义的非空字符串数组（按顺序用 `；` 连接展示）。`可作答案: false` 的词形可以猜，但不会作为答案被抽出；省略时默认可作答案。
  - 用 `/wordle -d <文件名>` 调用；完整语法、校验错误与重载方式见 [自定义词典说明](docs/custom_dict.md)。
- **半程援助**：猜测到一定程度未定位到任何正确字母时，`/hint` 可随机亮出一个该位置的正确字母
- **每日挑战**：每天每用户以 `/dailyword` 限玩一次（默认 UTC+8 凌晨 4:00 刷新）

### 直接猜词

- 开局后，本会话（群聊或私聊）的消息去掉首尾空白，如果**恰好是一个英文单词**且长度等于本局词长，就提交为猜测，不必 @ 机器人或加 `/`。例如 5 字母局里发送 `apple` 即可；`APPLE` 同样有效。
- 斜杠开头的内容仍按命令处理：`/hint`、`/guess apple`、`/wordle help` 不会被当作裸词猜测；未知斜杠文本也不会降级成猜测。含空格、标点或中文的聊天消息会被忽略。
- 没有进行中的本会话对局、词长不符时保持安静。重复词、不合法拼写会在有对局时反馈。不同群聊或私聊的对局互不干扰。

### Absurdle 对抗模式

不预设答案，每次猜测后保留对玩家最不利的候选子集，直到把候选集逼成 `{你的猜测}` 才算获胜。

- **难度**：`easy|normal|hard`（默认 `normal`）
- **候选词池**：合并全部内置与自定义词典中该长度的**可作答案**单词（小写去重；排除自定义的仅猜测词形）
- **滑动窗口**：棋盘固定显示 `长度+1` 行，超出后滚动展示最近行
- **公共字母提示**：`/hint` 亮出所有候选在相同位置上的唯一字母

## 指令列表

参数可组合使用，如 `/wordle -l 6 -d TOEFL`。


| 主指令            | 别名      | 子指令/参数    | 说明            | 例子                  |
|----------------|---------|-----------|---------------|---------------------|
| `/wordle`      | 猜词、wd   | （无）       | 快速来一局         | `/wordle`           |
|                |         | `-l <长度>` | 可选，默认 5       | `/wordle -l 6`      |
|                |         | `-d <词典>` | 可选，默认`CET4`   | `/wordle -d TOEFL`  |
| `/wordle help` | —       | —         | （独立）输出帮助      | `/wordle help`      |
| `/absurdle`    | wd_a    | （无）       | 对抗式无限猜词       | `/absurdle`         |
|                |         | `-l <长度>` | 可选，默认 5       | `/absurdle -l 6`    |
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
| `default_length`      | int    | 5    | 默认单词长度          |
| `default_dict`        | string | CET4 | 默认词典            |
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
- 词典数据存于 SQLite。自定义词典在插件启动或重载时扫描替换，**修改文件后需重启或重载插件**；旧版“热加载”说法不准确，已更正
- 跨词典随机抽词按单词去重，保证抽中概率均等

## 高中英语词表（可选）

[gaokao3500 自定义词典](examples/custom_dict/README.md) 依据 MIT 许可的开放词库 ECDICT 的 `gk` 高考标签整理，**不是教育主管部门发布的官方完整 3500 词名单**。它不内置在插件里，也不改变默认词典或默认词长；需要时把 [gaokao3500.json](examples/custom_dict/gaokao3500.json) 复制到插件数据目录的 `wordle_data/custom_dict/` 并重启或重载插件，再用 `/wordle -d gaokao3500 -l 5` 开局。词表只收 3～10 字母的单词，默认 `max_length=8` 时可选 3～8 字母；实际答案数量、长度分布、分类规则、来源和局限见[词表说明](examples/custom_dict/README.md)。生成器与来源许可见 [scripts/build_gaokao_dict.py](scripts/build_gaokao_dict.py)、[ECDICT-LICENSE.txt](examples/custom_dict/ECDICT-LICENSE.txt)。

## 测试

测试使用临时 SQLite 副本与隔离插件数据目录，不会改动内置词库。安装好 AstrBot 和 `requirements.txt` 的依赖后，在仓库根目录运行：

```bash
python -m pytest tests/test_input_rules.py tests/test_guess_commands.py tests/test_guess_entries.py tests/test_guess_policy.py tests/test_pipeline_order.py tests/test_custom_dict.py tests/test_gaokao_dict.py -q
```

词表生成器只需要 Python 标准库；重新生成它还需自行下载并校验对应的 ECDICT `ecdict.csv` 快照，原始 CSV 不随仓库分发。命令见[词表说明](examples/custom_dict/README.md)。

## 更新日志

版本更新记录见 [CHANGELOG.md](CHANGELOG.md)。

## 致谢

词库与棋盘卡片风格参考 [nonebot-plugin-wordle](https://github.com/noneplugin/nonebot-plugin-wordle) 项目。

## 许可证

MIT
