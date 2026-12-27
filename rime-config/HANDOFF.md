# Rime Weasel + 万象拼音调优 Handoff

> 最近更新：2026-12-22

## 简述

针对 Windows 本机 Rime 小狼毫（Weasel `0.17.4` → `0.18.0`）+ 万象拼音（Base `18.1.9` → `18.4.1`，小鹤双拼）使用后的痛点与进阶习惯进行排查、精简与定制：

1. 解决长时运行卡顿与 `WeaselServer` 内存膨胀（~114 MB → 15–20 MB）；
2. 解除 `` ` ``、`/`、`\` 劫持，实现 `/` 永远直接上屏 `/`、`\` 句中直接上屏「当句 + `、`」、`` ` `` 直接上屏；
3. 取消破折号 `——`，中文模式下 `Shift + -`（`_`）原样输出 `_`；
4. 数字后仅 `.` 与 `:` 直接上屏半角（免空格确认），数字后 `,` 保持中文全角逗号 `，`；
5. 停用 `R`（金额大写）、`V`（计算器）、拆字反查及 `/` 系列扩展（含 `stats.userdb` 统计）；
6. 新增主键盘 `0` 键临时切换单字模式（模式 A：单字置顶、词组排后，选词上屏或清空后自动复位，退出策略可配置）；
7. 建立英文驼峰专有词库包装方案，解决中间大写驼峰词（如 `WorkBuddy`）无法命中词典、无法记入 `en.userdb` 的问题。

---

## 关键决策与预期行为

- **零侵入本体原则**：所有方案改动仅写在用户目录（`%APPDATA%\Rime\`）的 `wanxiang.custom.yaml`、`wanxiang_english.custom.yaml`、`weasel.custom.yaml`、独立 Lua 脚本与独立词典中，不改万象本体文件，可安全配合 `wanxiang-tools` 更新（`wanxiang-tools` 仅覆盖包内文件，不删用户自建文件）。
- **版本选型结论**：继续选 **Base**（不需要辅助码故不选 Pro；保留核心词库、语法模型与中英混输，在 `wanxiang.custom.yaml` 按需裁剪即可，无需切到 Lite/Pure）。
- **外观与输入基础设置**：小鹤双拼、每页 `9` 个候选词（`menu/page_size: 9`）、配色方案 `flypy`。
- **中文模式下键位预期**：
  - `` ` `` → 直接上屏 `` ` ``（无反查、无复选框）；
  - `/` → 结束当前输入并直接上屏 `/`；
  - `\` → 单按输出 `、`，打字中途按直接结束当前输入并上屏「当句 + `、`」；
  - `_`（`Shift + -`）→ 无论半角/全角中文模式均原样输出 `_`，不再输出破折号 `——`；
  - 数字后 `.` `:` → 直接上屏半角英文标点，无需空格确认；
  - 数字后 `,` → 保持中文全角逗号 `，`，不再转为半角 `,`；
  - 常规中文输入中按主键盘 `0` → 临时开启单字优先（状态提示 `〔单字〕`），再按 `0` 关闭，选完当前字（含长句中局部选字）、整句上屏或清空输入后自动复位（不影响普通数字 `10`、小键盘 `0`、`N` 日期、`U` Unicode）。

---

## 根因与已完成变更

### 1. 小狼毫升级 & 万象升级至 `18.4.1`（2026-12-20）

- 小狼毫已从 `0.17.4` 升级至 **Weasel `0.18.0`**（初次直接覆盖安装曾报 `IPC exception - boost::archive::archive_exception: input stream error`，重启系统后重装恢复正常；原有 `custom_phrase.lua:206` 析构报错与 `navigator` 警告彻底消失，`WeaselServer` 内存降至 15–20 MB）。
- 万象通过 `wanxiang-tools` 更新至 **`18.4.1`**，主要上游变化：
  - 修复了 `18.1.9` 中 `charset_filter` 重复挂载的 Bug；
  - 用 `user_predict`（`user_predict*P/T/F`）取代了旧的 `context_reorder`；
  - `wanxiang.custom.yaml` 已同步对齐 `18.4.1`（`user_predict*P/T/F` 完整配套，未重新启用任何已停用组件）。

### 2. `wanxiang.custom.yaml` 与单字模式 Lua 脚本变更详情

参考配置见 [`config/wanxiang.custom.yaml`](config/wanxiang.custom.yaml) 与 [`config/lua/single_char_toggle.lua`](config/lua/single_char_toggle.lua)：

1. **字母表与声调**：
   - `speller/alphabet` 移除 `` ` ``、`/`、`\`、`0`；
   - `speller/initials` 移除 `/`；
   - `super_processor/enable_tone_fallback: false`（候选数 9 已占用 `1`–`9`，`0` 释放给单字模式）。
2. **标点行为（2026-12-22 更新）**：
   - `punctuator/digit_separators: ".:"`（2026-12-22 从 `", .:"` 移除了 `,`，使数字后 `,` 恢复中文全角 `，`，仅 `.` `:` 保持数字后半角）；
   - `punctuator/digit_separator_action: commit`（数字后 `.` `:` 直接上屏半角，免空格确认）；
   - `"punctuator/half_shape/`": "`"`（`` ` `` 直接上屏，取消 `["`", "```"]` 复选框）；
   - `"punctuator/half_shape/_": "_"` 与 `"punctuator/full_shape/_": "_"`（2026-12-22 新增，取消 `Shift + -` 的破折号 `——`，中文模式下原样输出 `_`）；
   - `punctuator/symbols: {}`（清空 `/xxx` 符号表）。
3. **Lua 截胡关闭**：
   - `quick_symbol_text/trigger: "^__DISABLED__$"`（禁用单字母 + `/` 快符，空串会回退默认值）；
   - `paired_symbols/trigger: "⌘"`、`wanxiang_english/trigger: "⌘"`、`wanxiang_lookup/key: "⌘"`（防止 `super_filter` / `super_sequence` 在打字中途按 `\` 时截胡 `punctuator` 候选，导致 `w\` 变成未确认状态）；
   - `key_binder/shijian_keys: ["o"]`（仅保留 `o` 前缀时间功能，移除 `/` 前缀）。
4. **组件裁剪（对齐万象 `18.4.1`）**：
   - `schema/dependencies` 移除 `wanxiang_reverse`；
   - `recognizer/patterns` 移除 `punct`、`super_sym*`、`super_emoji*`、`wanxiang_reverse`、`htj`、`number`（`R`）、`calculator`（`V`），`sjc` 改为 `^orc...`；
   - `engine/processors` 首位插入单字模式处理器，其余与 `18.4.1` 对齐；
   - `engine/segmentors` 移除 `affix_segmentor@wanxiang_reverse`；
   - `engine/translators` 对齐 `18.4.1` 保留 `lua_translator@*wanxiang.user_predict*T`，移除 `version_display`、`set_input_types`、`random_tools`、`input_statistics`、`super_symbols`、`number_conversion`（`R`）、`super_calculator`（`V`）、`reverse_lookup_translator@wanxiang_reverse`；
   - `engine/filters` 对齐 `18.4.1`（单份 `charset_filter` + `user_predict*F`），移除 `super_lookup`，在 `uniquifier` 前加入单字模式滤镜。
5. **0 键单字模式 Lua 脚本**：
   - `P` 处理器拦截 `abc` tag + 有候选 + 非功能模式下的主键盘 `0`，切换单字模式选项并立即刷新候选；
   - 退出策略可在 `wanxiang.custom.yaml` 中配置：
     - `exit_on_select: true`（通过 `select_notifier` 选完当前字即退出，含长句中局部选字；剩余音节自动刷新回词组模式）；
     - `exit_on_input: false`（进入单字模式后继续打字母暂不退出）；
     - `exit_on_backspace: false`（进入单字模式后按退格暂不退出；删空输入或上屏仍自动复位）；
   - `F` 滤镜激活时显示 `〔单字〕` 提示，将单汉字（`#s >= 3 and utf8.len(s) == 1`，排除单字母 ASCII `w`/`W`）流式置顶，多字词缓冲排后（上限 200），保证多音节输入也不空候选框。

### 3. 自造词与英文驼峰词库排查结论

- 关闭 `stats.userdb`（`input_statistics`）完全不影响自造词学习；中文自造词在 `wanxiang.userdb`，英文动态词频在 `en.userdb`，手动调序在 `sequence.userdb`，手动固定词库在自定义 `*.dict.yaml` / `custom_phrase.dict.yaml`。
- **`WorkBuddy` 为何输入上百次未被 `en.userdb` 记住，而 `DeepSeek` 可以**：
  - `dicts/en.dict.yaml` 中 `DeepSeek` 编码列本身含驼峰大写（`DeepSeek<Tab>DeepSeek<Tab>3`），手打 `DeepSeek` 直接命中词库并写入 `en.userdb`；
  - `dicts/en.dict.yaml` 中 `WorkBuddy` 编码列为全小写（`WorkBuddy<Tab>workbuddy<Tab>4`）；而 `wanxiang_english.schema.yaml` 的 `speller/algebra` 只派生全小写、全大写、首字母大写（`Workbuddy`）、前两字母大写（`WOrkbuddy`），**不派生中间大写驼峰 `WorkBuddy`**。手打 `WorkBuddy` 未命中词典、回车原样上屏，因此不会进 `en.userdb`。
- **自定义英文词表包装方案**：
  - **为什么不用 `packs` 而是 `import_tables` 包装**：`wanxiang_english` 的 `table_translator` 将每个英文词作为音节编进 `prism.bin`；若仅用 `packs` 外挂，原词典 `dicts/en` 里没有的新词（如 `CodeBuddy`）和驼峰编码（`WorkBuddy`）不在 `prism.bin` 中，仍会漏匹配。改用独立词库包装 `import_tables: [dicts/en]`，即可将官方词库与自定义词一起编进新 `prism.bin`，同时更新万象不会被覆盖，且原 `en.userdb` 词频记忆完整保留。
  - **写法规范**：编码列写驼峰（自动派生 5 种大小写打法），三列必须用 **Tab** 分隔；一般专有名词权重 `10`–`50`，高频/需优先展示设 `100`–`500`。

---

## 暂未实施的备忘方案（已调研可行性）

1. **搜狗 U 模式组字（如 `Uyjsi` → `词`）**：万象原生词库 `wanxiang_reverse.dict.yaml` 含 `词<Tab>yan'si'8` 等 36.7 万条部件编码，且 `wanxiang_algebra.yaml` 自带 `reverse/小鹤双拼`。未来需要时只需在 `wanxiang_reverse.custom.yaml` 选小鹤双拼、将 `wanxiang_reverse` 前缀改为 `U`（仅挂 segmentor + translator，不挂 `super_lookup` 滤镜，日常打字零过滤开销）。
2. **去掉日期 `o` 前缀，直接打 `rq` 在第 2–n 候选显示日期**：
   - **不可直接把 `key_binder/shijian_keys` 设为 `[""]`**：小鹤双拼下 `sj=san(三)`、`jq=jiu(就)`、`ww=wei(为)`、`xq=xiu(修)`、`jr=juan(卷)`、`nl=niang(娘)` 均是高频单音节，`shijian.lua` 会直接抢占正常打字；
   - **可行安全方案（二选一）**：① 写一个约 20 行的轻量 Lua translator，仅精确匹配 `rq`（或 `riqi`），以较低 `quality`（如 `2`）产出日期候选，排在第 1 常规词之后（第 2–n 位）；② 利用 `super_filter.lua` 原生支持候选文本中的 `\Y年\m月\d日` 动态时间变量，直接在 `custom_phrase.dict.yaml` 或自定义词典里配 `rq` 词条即可无脚本实现。

---

## 进度与后续事项

- [x] `` ` ``、`/`、`\`、数字后 `.` `:` 直出、Weasel `0.18.0` 升级与 `18.4.1` 补丁对齐（已验证通过）
- [x] 新增 `0` 键单字模式（模式 A，支持选字自动退出与退出策略配置）并关闭 `R`、`V`
- [x] 建立英文驼峰专有词库包装方案（`import_tables: [dicts/en]`）
- [x] 2026-12-22：取消数字后 `,` 变半角（仅保留 `.` `:` 在数字后变半角直出）；取消破折号 `——`（中文模式下 `Shift + -` 原样输出 `_`）
- [x] 2026-12-22：归档迁移至 `vibe/rime-config`，补全 `README.md`、参考配置与对话记录
- [ ] **待用户操作**：右键小狼毫托盘图标 → **重新部署**，实测本次新改动：
  1. 中文模式下输入 `1,` → 输出全角 `1，`，输入 `1.` / `1:` → 直接上屏半角 `1.` / `1:`；
  2. 中文模式下单按 `Shift + -` 或打字中途按 `Shift + -` → 原样输出 `_`（不再输出 `——`）。
- [ ] 后续每次通过 `wanxiang-tools` 更新万象后，核对 `wanxiang.schema.yaml` 的 `engine/` 列表是否有新增或改名模块需同步到 `wanxiang.custom.yaml`。
