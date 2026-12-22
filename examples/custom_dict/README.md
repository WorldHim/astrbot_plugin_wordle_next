# ECDICT 外置词典（8 个标签词表）

Wordle v3 不再向仓库提交词典 JSON 或 SQLite 词条库。8 份词典由 `scripts/build_ecdict_dicts.py` 从 MIT 许可的 [ECDICT](https://github.com/skywind3000/ECDICT) 固定快照按标签生成，托管在专用 GitHub Release **`dict-assets`**（附件仅 `manifest.json` 与以下 8 份 `.json`，不承载插件版本的源码归档）。

| 词典名 | 说明 | ECDICT 标签 | 词条总数 | 可作答案 | 仅猜测形 | 字节数 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `zk` | 中考核心词汇 | `zk` | 4,125 | 1,541 | 2,584 | 430,596 |
| `gk` | 高考词汇（不是官方 3500 定稿） | `gk` | 8,845 | 3,469 | 5,376 | 906,372 |
| `ky` | 考研词汇 | `ky` | 11,904 | 4,451 | 7,453 | 1,219,992 |
| `cet4` | 大学英语四级 | `cet4` | 9,386 | 3,556 | 5,830 | 965,856 |
| `cet6` | 大学英语六级 | `cet6` | 12,490 | 4,851 | 7,639 | 1,273,663 |
| `toefl` | 托福词汇 | `toefl` | 14,311 | 5,808 | 8,503 | 1,429,228 |
| `ielts` | 雅思词汇 | `ielts` | 11,390 | 4,276 | 7,114 | 1,169,528 |
| `gre` | GRE 词汇 | `gre` | 15,552 | 6,442 | 9,110 | 1,522,014 |

- 来源快照 commit：`39cfb9672c0906b63569e0453c2e6abfb9ab182a`。
- 原始 `ecdict.csv`：66,009,548 字节，SHA-256 `d1ecbdf9ee2b920afb6f430ca6b6bb9f559588cf0dff86e04bd255f9390843cc`，**原始 CSV 未提交到本仓库**。
- 许可：MIT，Copyright (c) 2025 Linwei。上游 `LICENSE` 的 SHA-256 为 `f8552dd246f61a4e064569eae6194a01c6b3d63b03bf27c6ca863593c549ed0f`，原文见同目录 [ECDICT-LICENSE.txt](ECDICT-LICENSE.txt)。
- 每份文件为 UTF-8 无 BOM、LF、两空格缩进；具体大小及 SHA-256 以 Release 的 `manifest.json` 为准（生成器写入、测试验证一致）。

## 安装与开局

**推荐：WebUI 一键下载。** 打开本插件「词典管理」页面的「ECDICT 外置词典」卡片，点击目标词典的「下载并安装」/「更新」。插件会从专用 Release 读取 `manifest.json`、下载对应文件、校验大小与 SHA-256、原子写入 `data/plugin_data/astrbot_plugin_wordle_next/custom_dict/` 并立即刷新缓存。之后在 AstrBot 插件配置的 `default_dict` 多选列表中勾选启用（默认 `[]`），即可用于 `/wordle`、每日挑战与 Absurdle；或用 `/wordle -d cet4 -l 5` 临时指定已安装词典。

**离线：手动安装。** 在浏览器打开 [dict-assets Release](https://github.com/WorldHim/astrbot_plugin_wordle_next/releases/tag/dict-assets)，下载 `<词典名>.json`：可用「词典管理 → 上传自定义词典」上传，或复制到 `<AstrBot 根目录>/data/plugin_data/astrbot_plugin_wordle_next/custom_dict/<词典名>.json` 后重启/重载插件。直接改目录后必须重启或重载；WebUI 上传/下载会立即生效。

词典文件最大 2 MB，八份均低于上限。仓库不预装任何词典；`default_dict` 默认空列表，首次使用请先安装再勾选。

**浏览、搜索与删除（v3.1.0+）。** 「词典管理」页面的「当前已加载词典」表格给每份已安装词典提供「删除」按钮（确认弹窗后移除其 JSON 与索引，自动从启用配置移除；进行中对局正在使用该词典时会阻止并提示先结束对局或 `/stop_game`）。「浏览与搜索词典」卡片可以按已安装词典浏览/搜索：中英文关键词（英文不区分大小写子串、中文释义子串）、长度 3～10、全部/可作答案/仅猜测形、分页，以及游戏同款三色反馈筛选——选择长度后输入同长度试填单词，点击每格方块切换 灰（字母不正确）→ 黄（字母正确但位置不对）→ 绿（位置正确），结果与游戏引擎 `_pattern` 的重复字母两遍判定完全一致，可与关键词筛选叠加。删除后的 ECDICT 词典在清单中恢复为「未安装」，可重新下载。完整操作说明见[自定义词典说明](../../docs/custom_dict.md)。

## 可玩范围

词典的键全部是小写 ASCII 英文字母，长度 3～10。默认 `max_length=8`，所以默认的 `-l` 范围是 **3～8**；要开 9、10 字母局，先在插件配置把 `max_length` 调为 9 或 10 并重载。所有长度的词条都会载入，但超过当前上限的长度不用于开局。

| 长度 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 合计 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 可作答案 | 212 | 591 | 630 | 602 | 556 | 410 | 279 | 189 | **3,469** |
| 仅猜测形 | 1 | 160 | 608 | 1,030 | 1,313 | 1,038 | 750 | 476 | **5,376** |
| 全部键 | 213 | 751 | 1,238 | 1,632 | 1,869 | 1,448 | 1,029 | 665 | **8,845** |

默认上限 8 时，3～8 字母可作答案的词共 **3,001** 个；9～10 字母另有 468 个可作答案的条目。

## 数据格式

顶层按小写字母排序，每个词条只有 `中释` 和（仅猜测形才出现的）`可作答案` 两个字段。

```json
{
  "abandon": {"中释": ["vt. 放弃, 抛弃, 遗弃, 使屈从, 沉溺, 放纵", "n. 放任, 无拘束, 狂热"]},
  "bored": {"中释": "a. 无聊的；烦人的；无趣的"},
  "walk": {"中释": ["n. 走, 散步, 步行, 行走的路程, 竞走, 散步场所", "vi. 走路, 步行, 处世", "vt. 走过, 遛, 使走, 护送...走"]},
  "walked": {"中释": "walk 的过去式和过去分词", "可作答案": false},
  "walking": {"中释": "walk 的现在分词", "可作答案": false},
  "walks": {"中释": "walk 的第三人称单数和复数", "可作答案": false}
}
```

- **`中释`**：可作答案的词条保留 ECDICT `translation` 的含中文释义行，按字面换行拆分并逐行去重、`strip` 和只保留有意义的中文行。只有一行保存为字符串，多行保存为**按源顺序的非空字符串数组**（本产物有 2,622 个数组词条和 6,223 个单字符串词条）。如 `bored` 原行的多个义项在 ECDICT 里本就用分号写在一行，插件不会再拆分。生成脚本当前统计 `gk_invalid_meaning_lines_dropped: 0`。
- **规则派生的仅猜测形**：`walked`、`walking`、`walks`、`abilities` 等只从 gk 词元的 `exchange` 正向字段生成，`中释` 写为对应词形的变化说明，显式带 `"可作答案": false`。同一形式有多个词元关系时以字符串数组保存多条说明，按词元名排序；`walk` 的 `-s` 与三单形式用“第三人称单数和复数”说明。
- **可作答案**：只有仅猜测形显式写 JSON 布尔 `false`，不会写 `"false"` 或数字；答案词条不写该字段（插件默认 `true`）。

## 分类规则

生成器是仓库根目录的 [`scripts/build_ecdict_dicts.py`](../../scripts/build_ecdict_dicts.py)（`scripts/build_gaokao_dict.py` 保留为单份 gk 的兼容入口），仅使用 Python 标准库。每个词典只收集 `tag` 含自身标签的记录，其余规则与 gk 一致；规则匹配的人工例外表仅对当前词典中实际出现的规则变形生效（gk 保留全表强校验，避免例外登记退化）。下面的逐项统计针对 gk 词表。

1. **收词范围**：`tag` 按空白切分后含 `gk`。`word` 只保留小写或 Titlecase 规范化的纯 ASCII 字母单词；全大写、混合大小写、含标点/空格、非字母以及含非 ASCII 字符的原始记录排除。只要 3～10 字母且 `translation` 至少有一行含中文的 gk 词进入范围。没有有效中文释义的 gk 词（本次为 0）不进入答案池。
2. **释义清洗**：只取 `translation`，按字面 `\n`/`\r\n` 分行，去空白、去重保序、只保留含汉字的行。答案条目最多本次观测到 7 行；不改写为考试解释。
3. **识别关系**：解析 ECDICT `exchange` 的 `0:` 词元、`p` 过去式、`d` 过去分词、`i` 现在分词、`3` 三单、`s` 复数、`r` 比较级、`t` 最高级。`1:` 仅用来补充词形自身 `0:` 的标签，不用作造词来源；空项忽略。分类同时看 gk 词自身 `0:` 和 ECDICT 其它规范词元的正向词形。
4. **规则变形 vs 特殊变形**：用标准拼写规则匹配实际词元关系，包括复数/三单（+s、+es 等）、过去式/分词（+ed/+d、y→ied、重读闭音节双写等）、-ing（去 e、ie→ying、双写等）、比较级和最高级。不规则变形的拼写不匹配，**保留为答案，不设 `可作答案: false`**。只收关系确实存在的常见 gk 不规则词，见下节。
5. **规则匹配的人工例外**：规则变化本身有独立常用名词、形容词、副词或感叹词义时，人工按 ECDICT 中释复核后保留为答案，`ANSWER_EXCEPTIONS` 共 **89 个**，每个在脚本里逐条写理由。其余规则匹配的 gk 词才降为仅猜测形（本次为 `skipping`、`souvenirs` 两个）。
6. **派生仅猜测形（不凭空造词）**：以全部 gk 词元（含因过短/过长不作为答案的 gk 词元；例外词也可作词元；若唯一来源原形不在 gk 中，如 `souvenir`，允许该原形作词元）的 `exchange` 正向词形为候选。候选必须同时满足：3～10 位小写英文；是标准拼写规则的实际变形；在 ECDICT 的 3～10 规范全量表有独立行且有有效中文释义；该行自己的 `0:` 指回词元（双向证据）；且不在答案集合。答案优先，绝不把独立词从答案池降级。候选的 ECDICT 行只用来验证词形和中文，不用它的英文或翻译作输出。
7. **稳定输出**：所有集合排序后输出，词条顺序固定；不经网络修改数据；同一快照重复生成字节一致。

## 实际规则结果

| 项目 | 数量 | 说明 |
| --- | ---: | --- |
| ECDICT 原始 CSV 行数 | 770,611 | 校验过的 ECDICT 快照 |
| 含 `gk` 标签的原始记录 | 3,677 | 加其它标签均可 |
| 排除：全大写或混合大小写 | 8 | 如 `TV`、`CD`、`OK`、`AIDS`、`FAX`、`Mr`、`AM` 等缩写 |
| 排除：非纯字母/含标点 | 3 | `Mr.`、`Ms.`、`no.` |
| 规范小写归并后的 gk 词 | 3,666 | 无重复小写 |
| 短于 3 / 长于 10 的规范 gk 词 | 27 / 168 | 不截断、不作为答案；其 gk 词元关系可派生长度合规的猜测形 |
| 3～10 字母且有有效中文的 gk 词 | 3,471 | 进入分类的 gk 范围 |
| 有屈折关系的 gk 词 | 112 | 其余 3,359 个是无屈折关系的原形/独立词，直接为答案 |
| 无屈折关系的答案 | 3,359 | — |
| 不规则变形保留为答案 | 21 | 名单见下节 |
| 规则变形中有独立词义，保留为答案 | 89 | `ANSWER_EXCEPTIONS` 表 |
| 规则变形仅作猜测的 gk 词 | 2 | `skipping`、`souvenirs` |
| 从 gk 词元派生的仅猜测形总数 | 5,376 | 含上述 2 个；全部显式 `可作答案: false` |
| **可作答案合计** | **3,469** | 3,359 + 21 + 89，最大长度 10 |
| **总键数** | **8,845** | 3,469 + 5,376 |

**21 个保留为答案的不规则变形**：

`bent`（bend）、`better`（good）、`bit`（bite）、`born`（bear）、`bound`（bind）、`broken`（break）、`drunk`（drink）、`found`（find）、`ground`（grind）、`lay`（lie）、`left`（leave）、`mistaken`（mistake）、`rent`（rend）、`rose`（rise）、`shot`（shoot）、`spoken`（speak）、`thought`（think）、`worn`（wear）、`worse`（bad）、`worst`（bad）、`wound`（wind）。

其中 `found`、`left`、`bit`、`rose`、`wound` 等同时有独立词义，`worse`/`worst` 比较级不规则；它们全部按**答案**保留，不写仅猜测标记。`drunk` 等还保留了 ECDICT 的原行全部中文释义。

**规则匹配但保留为答案的 89 个例外**（括号是简短理由，逐条完整理由在生成器的 `ANSWER_EXCEPTIONS`）：

- 形容词/分词形容词：`accustomed`（惯常的）、`addicted`（沉溺的）、`amazing`（令人惊异的）、`bored`（无聊的）、`boring`（烦人的）、`crowded`（拥挤的）、`delighted`（高兴的）、`disabled`（有缺陷的）、`disgusting`（令人厌恶的）、`disturbing`（令人不安的）、`flaming`（燃烧的）、`freezing`（冰冻的）、`fried`（油炸的）、`furnished`（有家具的）、`gifted`（有天才的）、`learned`（有学问的）、`married`（已婚的）、`pleased`（高兴的）、`puzzled`（困惑的）、`tired`（疲累的）、`willing`（乐意的）、`worried`（担心的）、`wounded`（受伤的）。
- 有独立名词/其它词义的 ing/ed 形式：`beginning`（开始）、`being`（存在/生物）、`boating`（划船）、`bowling`（保龄球）、`boxing`（拳击）、`building`（建筑物）、`crossing`（渡口/交叉点）、`drawing`（图画）、`ending`（结尾）、`evening`（傍晚）、`feeling`（感觉）、`following`（部下/下列的）、`founding`（铸造）、`gardening`（园艺）、`greeting`（问候）、`hearing`（听觉/听讯）、`leading`（领导/主要的）、`living`（生活/活着的）、`meaning`（意义）、`meeting`（会议）、`nursing`（护理）、`opening`（开始/口子）、`outgoing`（外向的）、`outing`（郊游）、`painting`（绘画）、`parking`（停车）、`printing`（印刷）、`reading`（阅读）、`running`（赛跑/流动的）、`sailing`（航行）、`saying`（谚语/言论）、`shooting`（射击）、`shopping`（购物）、`smoking`（吸烟）、`spelling`（拼写）、`stocking`（长袜）、`suffering`（苦难）、`swimming`（游泳）、`thinking`（思考）、`training`（训练）、`warning`（警告）、`wedding`（婚礼）、`writing`（书写/著作）。
- 独立复数名词：`bedclothes`（铺盖）、`chips`（炸土豆条/筹码）、`chopsticks`（筷子）、`clothes`（衣服）、`customs`（海关）、`regards`（问候）、`repairs`（备件/修理费）、`scissors`（剪刀）、`scores`（大量/得分）、`shorts`（短裤）、`sunglasses`（太阳镜）、`works`（工厂/著作）。
- 其它：`cheers`（感叹词，干杯）、`cleaner`（清洁工/清洁剂）、`drier`（干燥机）、`does`（do 的第三人称单数，高频功能词）、`feed`（动词喂/饲料）、`later`（副词以后）、`latest`（最新）、`means`（方法/手段）、`number`（数字/计算）、`stranger`（陌生人）、`weed`（杂草/除草）。

例外表必须与真实 gk 关系一致；如果数据快照变化导致登记的词不是规则匹配候选，脚本会报错而非静默放错分类。`skipping` 的 ECDICT 中释只有 `[计] 跳跃`，`souvenirs` 只有 `souvenir 的名词复数`，两者没有独立常用词义的证据，所以作为仅猜测形。

**派生候选的淘汰计数**（按关系逐项检查，不是互斥候选数）：`form_not_in_ecdict` 14、`already_answer` 86、`irregular_or_unknown_variant` 326、`no_reciprocal_lemma` 265。最终生成的唯一仅猜测形为 5,376 个。例如有 `walked`、`walking`、`walks`、`abilities`、`doing`；不会生成不存在的 `goed`、`writed`、`childs`、`teached`。

## 局限与取舍

- **不是官方 3500 定稿**：ECDICT `gk` 是开放词库的考试标签，本次 3,469 个答案不等于 3500 条官方名单；不要用它代替当地高考考试说明。
- **长度截断**：3 字母以下和 11 字母以上的 gk 原形/变形按插件范围排除，168 条过长 gk 记录不在答案池（如 `accommodation`、`challenging`、`grandparents`）；不截断拼写。默认 `max_length=8` 时，9～10 字母的 468 个答案还要调高上限后才会被抽到。`be/do/go/ox` 等过短 gk 词元可以贡献规则猜测形，但自身不作答案。
- **不在 gk 名单的词**：`went`、`children`、`men`、`women`、`feet`、`teeth`、`mice`、`begun`、`known`、`spoke`、`taught` 等本身没有 `gk` 标签，按范围不进入本词表（既不是答案，也不是仅猜测形）；并不代表它们不规则就可以猜测。它们若为真实英文单词，可能仍被插件的全局拼写检查接受，但不是本文件为此背书的词条。`was`、`were`、`is`、`am` 也因长度、标签、全大写或 ECDICT 关系不完整而不在本文件；这是数据范围，不是插件功能缺陷。
- **独立词例外为人工判断**：89 个规则变化词被保留主要看 ECDICT 给出的词性和常用义；边缘词可能还有可争议的归类。不规则 21 个由拼写规则自动保留，没有因为出现在变形表就一律降级。
- **规则表是标准拼写近似**：只匹配常见英式/美式拼写（如 `learned/learnt` 取能由规则生成的 `learned`；不规则 `learnt` 不造词）；英式双写 `travelled` 等可能不匹配，因而不会由本脚本造出；宁缺不编。派生必须正向+反向 exchange 都回指，源里 `0:` 错拼、缺行或不合规则的形式会丢弃，因此仅猜测形不是英语词形全集。
- **Titlecase 与释义口径**：`China/Monday/African` 等 Titlecase 按小写保留；`a/be/do` 等按长度过滤。释义直接沿用 ECDICT 中文原行（含 `[计]` 之类领域标记及原顺序），未人工改写；有时可能与高考语境不贴切。
- **需重载**：修改文件后必须重启 AstrBot 或重载插件才生效；重载后缓存替换，旧版内容不残留。

## 复现与核验

需要自行下载并校验上面的 ECDICT 原始 CSV（不随仓库分发），然后运行：

```bash
python scripts/build_ecdict_dicts.py \
  --input /path/to/verified-ecdict.csv \
  --out-dir dist/dicts \
  --page-url "https://github.com/WorldHim/astrbot_plugin_wordle_next/releases/download/dict-assets"
```

命令会写出 `zk.json`、`gk.json`、`ky.json`、`cet4.json`、`cet6.json`、`toefl.json`、`ielts.json`、`gre.json` 与 `manifest.json`。`--generated-at` 可固定时间戳使 manifest 完全可复现。脚本不联网，校验 CSV 哈希，缺列时以非零退出码报错。旧入口 `scripts/build_gaokao_dict.py --input ecdict.csv --output gk.json` 仍可单独生成与 `gk.json` 字节一致的高考词典。

仓库测试不访问网络、不要求原始 CSV：fixture 覆盖 8 词典/manifest 格式与哈希、缺列报错、gk 确定性以及无大产物入库；设置环境变量 `GAOKAO_ECDICT_CSV` 指向校验过的 CSV 时可运行整份复现（gk 的 SHA-256 应为 `b1af604a0228e427434a45a927912c4c896d95e15ab1d9215a29d4f7e182fc04`，可作答案 3,469、仅猜测形 5,376）。

发布由 [`.github/workflows/publish-dicts.yml`](../../.github/workflows/publish-dicts.yml) 负责：手动触发或生成器脚本变更时重建、校验哈希，并把 9 个附件（manifest + 8 词典）上传到固定 tag `dict-assets` 的 Release。也可在本地 `gh release upload dict-assets dist/dicts/*.json --clobber` 更新同一 Release；插件 `data_source.DEFAULT_MANIFEST_URL` 默认指向该 Release 的 `manifest.json`。
