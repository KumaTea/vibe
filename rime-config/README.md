# rime-config

Windows **Rime 小狼毫（Weasel `0.18.0`）+ 万象拼音（Base `18.4.1`，小鹤双拼）** 的个人深度定制、性能减负与防按键劫持配置方案。

所有改动严格约束在用户补丁（`*.custom.yaml`）、独立 Lua 脚本与自定义词库中，**不修改万象方案本体文件**，可安全配合 `wanxiang-tools` 日常更新。

---

## 专供 AI Agent 的实现规格

如果你希望让自己的 AI Agent 结合你的操作系统、双拼/全拼方案与输入习惯，从零调优或复刻一套同类 Rime + 万象配置，可直接把以下需求与约束交给它：

- **基础选型与外观**：
  - 引擎：Windows Rime 小狼毫（Weasel `0.18.0+`，规避 `0.17.x` 长时运行卡顿与旧版 `librime-lua` 析构报错）。
  - 方案：万象拼音 **Base**（不需辅助码故不选 Pro；保留完整词库、语法模型与中英混输，在 `wanxiang.custom.yaml` 中按需裁剪而非切 Lite/Pure）。
  - 拼写与界面：**小鹤双拼**、每页 **9 个候选词**（占用主键盘 `1`–`9`，释放 `0`）、配色方案 `flypy`。
- **核心标点与防劫持习惯（必须满足）**：
  - **解除 `` ` ``、`/`、`\` 四层拦截**：从 `speller/alphabet` 移出 `` ` ``、`/`、`\`（及 `0`），从 `speller/initials` 移出 `/`；清空 `punctuator/symbols: {}`；将 `quick_symbol_text/trigger` 设为永不匹配正则 `"^__DISABLED__$"`；将 `paired_symbols/trigger`、`wanxiang_english/trigger`、`wanxiang_lookup/key` 改为不可键入字符 `"⌘"`（空字符串会回退默认值），避免滤镜在 `punctuator` 推入 `\` 后截胡候选框。
  - **`` ` ``**：中文模式下单按或句中按均直接上屏半角 `` ` ``（取消 `["`", "```"]` 复选框，无拆字反查）。
  - **`/`**：中文模式下单按或句中按均结束当句并直接上屏半角 `/`，不弹出符号菜单。
  - **`\`**：中文模式下单按直接输出顿号 `、`；打字中途按 `\` 直接将「当前候选句 + `、`」一起上屏。
  - **`_`（`Shift + -`）**：取消破折号 `——`，无论半角或全角中文模式下均原样输出半角下划线 `_`（不拦截 `-` 翻页）。
  - **数字后标点直出**：仅对 `.` 与 `:` 启用数字后半角直出（`punctuator/digit_separators: ".:"` + `punctuator/digit_separator_action: commit`），无需再按空格确认；**数字后的 `,` 保持中文全角逗号 `，`**。
  - **其余标点**：`，。！？“”（）【】《》` 等中文标点保持万象默认行为不变。
- **主键盘 `0` 键临时单字模式（模式 A）**：
  - 关闭声调回落（`super_processor/enable_tone_fallback: false`），将 `0` 从 `speller/alphabet` 移出。
  - 编写轻量独立 Lua 处理器 + 滤镜：仅在常规中文拼写（`abc` 段 + 有候选框 + 非功能模式）按主键盘 `0` 时触发，状态提示 `〔单字〕`，将单汉字（`#s >= 3 and utf8.len(s) == 1`，排除单字母 ASCII）流式置顶，多字词缓冲排后兜底（上限 200），保证多音节输入不白屏。
  - 退出行为需可配置：默认 `exit_on_select: true`（选完当前字即退出，含长句中局部选字）、`exit_on_input: false`、`exit_on_backspace: false`；整句上屏或删空输入始终自动复位；不影响普通数字 `10`、小键盘 `0`、`N` 日期、`U` Unicode。
- **性能减负与模块裁剪**：
  - 停用拆字/笔画反查（`wanxiang_reverse`、`super_lookup`）、`/` 系列扩展（`version_display`、`set_input_types`、`random_tools`、`input_statistics`、`super_symbols`）、`R` 金额大写（`number_conversion`）与 `V` 计算器（`super_calculator`）。
  - 停用 `stats.userdb` 统计不影响自造词学习（中文自造词保存在 `wanxiang.userdb`，英文动态词频保存在 `en.userdb`，手动调序保存在 `sequence.userdb`）。
  - 保留 `o` 前缀时间（`key_binder/shijian_keys: ["o"]`）、`N` 日期、`U` Unicode、`email`/`url` 识别、中英混输，并与上游 `wanxiang.schema.yaml` 的 `engine/` 管线（如 `18.4.1` 的 `user_predict*P/T/F`）保持同步。
- **自定义词库规范**：
  - **中文固定词库**：独立 `*.dict.yaml` 通过 `translator/packs/+` 挂载，第二列使用带声调拼音，三列以 Tab 分隔。
  - **英文驼峰专有词库**：因 `wanxiang_english` 的 `speller/algebra` 仅派生全小写、全大写、首字母大写、前两字母大写，**不派生中间大写驼峰**（如 `WorkBuddy`），且 `table_translator` 仅检索编入 `prism.bin` 的词条，应通过 `import_tables: [dicts/en]` 包装独立词库并替换 `wanxiang_english` 的 `dictionary`/`prism`（保留原 `user_dict: en` 不丢词频）；词条编码列写驼峰（一次性支持 5 种大小写打法），权重参考 `10`–`50`（常规）或 `100`–`500`（高频置顶）。
- **升级安全红线**：
  - 所有改动仅写入用户自定义文件，绝不直接编辑上游本体；每次用 `wanxiang-tools` 升级万象后，只需核对上游 `wanxiang.schema.yaml` 的 `engine/` 模块增删改名并同步到 `wanxiang.custom.yaml`。

---

## 当前定制与习惯一览

| 类别 | 具体行为 / 配置 | 实现方式 |
| --- | --- | --- |
| 基础环境 | Weasel `0.18.0` + 万象 Base `18.4.1` | 升级至 `0.18.0` 后 `WeaselServer` 内存由 ~114 MB 降至 15–20 MB |
| 方案与界面 | 小鹤双拼、每页 9 候选、`flypy` 配色 | `wanxiang.custom.yaml` + `weasel.custom.yaml` |
| `` ` `` 键 | 中文模式下直接上屏半角 `` ` ``，无反查无选框 | 移出 `alphabet` + `"punctuator/half_shape/`": "`"` + 停用 `wanxiang_reverse` |
| `/` 键 | 中文模式下单按或句中按直接结束当句并上屏 `/` | 移出 `alphabet`/`initials` + 清空 `punctuator/symbols` + 禁用 `quick_symbol_text` 与 `/` 扩展 |
| `\` 键 | 单按输出 `、`，打字中途按直接上屏「当句 + `、`」 | 移出 `alphabet` + 将 `paired_symbols`/`wanxiang_english`/`wanxiang_lookup` 触发符改为 `"⌘"` |
| `_` 键（`Shift+-`） | 取消破折号 `——`，中文模式下原样输出 `_` | `"punctuator/half_shape/_": "_"` + `"punctuator/full_shape/_": "_"` |
| 数字后标点 | 数字后 `.` `:` 直接上屏半角（免空格确认）；数字后 `,` 保持中文全角 `，` | `punctuator/digit_separators: ".:"` + `punctuator/digit_separator_action: commit` |
| `0` 键单字模式 | 常规拼写按主键盘 `0` 开启 `〔单字〕` 并将单字置顶、词组排后；选字/上屏/清空自动退出 | 移出 `0` + 关闭声调回落 + `lua/single_char_toggle.lua` |
| 保留功能 | `o` 时间（`orq`/`osj`/`onl`/`oxq`）、`N` 日期、`U` Unicode、`email`/`url`、中英混输、自造词学习 | `recognizer/patterns` 与 `engine/` 精准保留 |
| 已停用重型模块 | 拆字反查、`R` 金额大写、`V` 计算器、`/` 系列符号与统计（`stats.userdb`） | `wanxiang.custom.yaml` 裁剪 `dependencies`/`engine/*` |
| 自定义词库 | 中文固定词库（`packs/+`）+ 英文驼峰专有词库（`import_tables: [dicts/en]`） | `custom_zh.dict.yaml` + `custom_en.dict.yaml` + `wanxiang_english.custom.yaml` |

### 暂未实施的调研备忘

1. **搜狗 U 模式部件组字（如 `Uyjsi` → `词`）**：万象自带 `wanxiang_reverse.dict.yaml`（36.7 万条部件词条）及 `wanxiang_algebra.yaml` 的 `reverse/小鹤双拼`。需要时仅挂载 `affix_segmentor@wanxiang_reverse` + `reverse_lookup_translator@wanxiang_reverse` 并将前缀改到 `U`（不挂 `super_lookup` 滤镜），日常打字零额外过滤开销。
2. **去掉 `o` 前缀直接打 `rq` 在第 2–n 位出日期**：不可直接把 `shijian_keys` 设为 `[""]`（小鹤双拼下 `sj`/`jq`/`ww`/`xq`/`jr`/`nl` 均与高频单音节冲突）；安全方案为写 ~20 行仅精确匹配 `rq` 的低权重 Lua translator，或在 `custom_phrase.dict.yaml` 中利用 `super_filter.lua` 原生支持的 `\Y年\m月\d日` 动态时间变量。

---

## 对话与技术文档入口

- **完整 AI 协作排查与调优实录**：[`chat-export/INDEX.md`](chat-export/INDEX.md)（[`001.md`](chat-export/001.md)）
- **详细技术交接与变更记录**：[`HANDOFF.md`](HANDOFF.md)

---

## 目录结构

```text
rime-config/
├── README.md                                  # 项目主文档、AI 实现规格与定制习惯总览
├── HANDOFF.md                                 # 完整排查根因、变更日志与后续维护记录
├── chat-export/                               # 完整排查与定制协作对话实录
│   ├── INDEX.md
│   └── 001.md
└── config/                                    # 可直接参考复用的用户补丁、词库模板与 Lua 脚本
    ├── wanxiang.custom.yaml                   # 万象主方案补丁（对齐 18.4.1）
    ├── wanxiang_english.custom.yaml           # 英文专有词库挂载补丁
    ├── weasel.custom.yaml                     # 小狼毫配色方案（flypy）
    ├── custom_en.dict.example.yaml            # 英文驼峰专有词库模板（含 WorkBuddy / CodeBuddy 示例）
    ├── custom_zh.dict.example.yaml            # 中文固定词库模板（带声调拼音示例）
    └── lua/
        └── single_char_toggle.lua             # 主键盘 0 键临时单字模式脚本（模式 A）
```

---

## 使用与维护说明（参考配置）

1. 将 `config/` 下的 `wanxiang.custom.yaml`、`wanxiang_english.custom.yaml`、`weasel.custom.yaml` 与 `lua/single_char_toggle.lua` 复制到 Rime 用户目录（Windows 默认 `%APPDATA%\Rime\`）。
2. 如需启用自定义中/英文词库，将 `custom_en.dict.example.yaml`、`custom_zh.dict.example.yaml` 分别重命名为 `custom_en.dict.yaml`、`custom_zh.dict.yaml`（三列必须以 **Tab** 分隔；若暂不需要中文固定词库，可注释 `wanxiang.custom.yaml` 中 `translator/packs/+` 下的 `custom_zh`）。
3. 右键小狼毫托盘图标 → **重新部署**（首次编译英文词库 `custom_en.prism.bin` 会多耗时 2–3 秒）。
4. 每次通过 `wanxiang-tools` 更新万象本体后，对照新版 `wanxiang.schema.yaml` 的 `engine/` 列表核查是否有新增或改名模块需同步到 `wanxiang.custom.yaml`。
