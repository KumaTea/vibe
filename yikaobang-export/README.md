# yikaobang-export · 医考帮题库获取（Android 无障碍批采方案）

在已拥有对应题库访问权限的前提下，利用 Android 模拟器（MuMu Android 12）+ **医考帮「背题模式」** + **AutoX.js v7 无障碍控件直读** + Windows PowerShell 7 / ADB 编排，低速、可断点续跑、零做题记录污染地结构化导出题干、选项、答案、解析、考点、大纲、全站统计与难度星级的完整思路、提示词与参考脚本。

> 本子项目在 `vibe` 仓库中面向 AI Agent 开源**需求规格、完整 AI 协作对话实录、演进排错记录与参考采集/校验脚本**；不含任何题库正文、个人作答记录、抓包文件或截图。目前已以某规培结业理论考核全库 50 章、6,231 个答题位置的完整采集结果作为效果参照；后续若进一步处理为定制刷题工具，将再补充更新本文档。

---

## For Agents（实现规格与核心思路）

如需让 AI Agent 针对你的考试科目、模拟器环境或新版医考帮从零复刻同类采集与校验流水线，可直接提供以下需求、数据契约与工程约束：

### 1. 技术路线与核心判断
- **首选 Android 无障碍服务直读渲染文本（AutoX.js v7）**，不依赖网络层逆向解密，也不走截图 OCR：
  - `adb shell uiautomator dump` 在医考帮单题页与答题卡页可能返回 `null root node`，但 **Android 无障碍服务（AutoX.js）依然可以直接读取题页绝大多数文本控件**；
  - 相比 OCR，控件直读天然保留 `10⁹/L` 等上下标与临床符号，不会被浮动面板遮挡，且无需人工逐条校对识别错字；
  - 仅在个别纯图标字段（如无文字/无 `contentDescription` 的 5 颗难度星标）上，才辅助使用**纯内存截图像素采样**（不落盘图片）。
- **只读背题模式（零污染）**：进入每章答题卡后，必须先验证并锁定 5 行筛选状态——`斩题 / 题型 / 分类 / 大纲` 全选「全部」，`模式` 选「背题模式」。该模式下未做题直接展示正确答案与标准解析，全程不提交任何作答，不影响账号原有做题统计。

### 2. 环境准备与最小权限契约
- **运行载体**：Windows（PowerShell 7 + ADB）负责目录读取、配置下发、状态轮询、崩溃检测、逐章导出与校验；Android 12 模拟器（默认 ADB 序列号 `127.0.0.1:16384`，安装 AutoX.js v7 mini `org.autojs.autoxjs.v7` 与已登录的医考帮 `com.yikaobang.yixue`）负责界面读取与逐题落盘。
- **临时权限边界**：
  - 采集启动前授予 AutoX.js 无障碍服务与 `MANAGE_EXTERNAL_STORAGE`（仅用于读写本机下发配置及应用专属目录 JSON）；
  - 仅当开启难度星级采集时，额外同意 Android 系统 `MediaProjection` 屏幕捕获弹窗（截图驻留内存，不写入磁盘）；
  - 每次作业完成、暂停或异常退出时，自动撤回无障碍与文件访问权限并回显核验结果。
- **章节目录输入**：通过 `chapters.json` 提供科目栏目、二级分类、章节 ID、章节名与预期题量（结构见 [`chapters.example.json`](chapters.example.json)），用于全库导航与题量强校验。

### 3. 题页控件映射与边界特例处理（参照医考帮 `2.8.1.1` / `2.8.6.5`）
- **预加载过滤**：题页采用 `ViewPager`（`questiondetails_viewPager`），会同时在控件树中保留前后预加载页面。采集时必须按可见边界过滤（丢弃 `right <= left` 或 `bottom <= top` 的离屏节点），并始终校验页眉章节名、分类名与 `当前题号 / 本章总题数`（`pagenumtv`）。
- **核心 Resource ID 契约**（前缀 `com.yikaobang.yixue:id/`）：

| 语义 | Resource ID | 读取要点 |
| --- | --- | --- |
| 章节名 / 分类名 | `questiondetails_tv_title` / `include_title_center` | 用于每题强校验，防止串章 |
| 页码 / 题型 | `pagenumtv` / `typeStr` | `^(\d+)\s*/\s*(\d+)$`；识别 A1、A2、A3/A4、案例分析 |
| 题干 / 病例页签 | `titletv` / `tv_column_name` | 病例题按纵坐标区分上方共用题干与下方当前子题题干；页签匹配 `^第\d+问$` |
| 选项 | `QuestionOptions_item_tv_content` | 正则提取 `^([A-Z])[.．、]` 去重并按字母排序 |
| 答案 / 大纲 / 考点 / 解析 | `questiondetails_tv_Answer` / `questiondetails_tv_outline` / `questiondetails_tv_content_ques1` / `questiondetails_tv_contents` | 答案提取全部大写字母并校验均存在于已读选项中；考点/大纲无正文时留 `null` |
| 全站统计 / 标签 / 题源 / 更新 / 纠错 | `questiondetails_tv_statistics` / `bqview` / `sourcetv` / `tv_edit_time` / `tv_correction` | 从统计原文解析收藏数、全站作答次数、答对次数、正确率；过滤占位标签「点击为本题添加标签」 |
| 难度星级 | `textView_difficulty` + `questiondetails_layout_diff` | 无可读文字时，以「难度：」文本行右边界与字高比例定位 5 颗星中心像素，按金色/灰色 RGB 阈值计数 `0–5` |
| 滚动列表 / 主翻页 | `pinnedSectionListView` / `questiondetails_viewPager` | 下滑读完整解析；主翻页优先调用无障碍 `scrollForward()` |

- **四个实测必须处理的 UI 特例**：
  1. **A3/A4 与案例分析多子题**：答题卡把病例各问分别计入编号，但主翻页会跳过整组直达下一题。须在病例页内依次切换 `第1问..第k问`，先推进一步核对下一页题号恰好等于 `起始号 + k`，再给各子题赋连续 `original_number` 并整组原子落盘。
  2. **跨题号关联页签**：少数 A1/A2 或病例题的「关联题」页签实际对应本章其他非连续答题卡号（如第 42 题与第 72 题、第 4 题与第 10 题）。检测到切换页签后题号非连续（或共用题干为空）时，不强行合并成病例组，按当前答题卡原题号独立保存（有共用题干则随题保留），随后退回答题卡打开下一个预期编号。
  3. **长图跳过首选项**：含高图题目（如心电图长图）在常规下滑时可能一次跨过选项 A。若读到解析后发现选项字母不满足 `A, B, C...` 连续序列，执行短步长向上回滚补读。
  4. **目录点击与弹窗干扰**：目录切栏目、展开分类与滚动优先使用无障碍点击/滚动并复核 `selected` 状态；检测到已知可延后更新弹窗（`umeng_update_id_cancel`「下次再说」）或首页推广弹窗（`banner` + `close`）时自动关闭；遇到未识别弹窗（`alertTitle` / `tv_dialog_title`）或离开前台立即进入 `blocked` 停止，保留断点。

### 4. 输出数据契约（JSONL）与解析注意事项
- 按章节输出 UTF-8（无 BOM）JSONL，每行一条主记录，按起始题号严格升序，展开后覆盖 `1..count` 全部连续答题位置：
  - **单题结构**：`{ chapter, number, displayed_total, displayed_label, type, question: { stem, options: [{label, text}], answer, answer_keys, outline, point, explanation, source, difficulty, difficulty_stars, updated, statistics: { text, favorite_count, all_attempts, all_correct, all_accuracy_percent }, tags, correction_count } }`
  - **连续多子题病例结构**：`{ chapter, number, displayed_total, displayed_label, type, shared_stem, sub_questions: [ { ...单题字段, tab: "第1问", original_number: 25 }, ... ] }`
- **下游解析坑点**：App 文本中可能含 Unicode 行/段分隔符（`\u2028` / `\u2029`，全库实测出现 10 条）。在 Python 中读取 JSONL 时**切勿使用 `str.splitlines()`**（会在 `\u2028` 处错误断行导致 `JSONDecodeError`），应直接按文件行迭代（`for line in fh:`）或在写入端显式转义。

### 5. 节拍、原子断点、无人值守监看与不可变补采
- **低速节拍**：翻题、切子题、点击目录或答题卡等交互动作完成后，至少等待 **2 秒**（参数可调高）再发起下一次动作；跨章至少休息 **30 秒**；全程单实例文件锁（`runner.lock` / `watch.lock`）防并发冲突。
- **原子落盘与断点续跑**：每条主记录先写入 `NNNNN.json.tmp` → `FileDescriptor.sync()` → 原子 `renameTo(NNNNN.json)`。每次续跑先核验目录内已落盘记录的章节元数据、App 版本及 `1..k` 连续性，再从答题卡直接跳转至 `k + 1`。
- **无人值守监看与故障自愈**：
  - 轮询 `status.json`，每完成一章立即拉取至宿主机并校验合并为 `<chapter_id>.jsonl`；
  - 仅在 `adb logcat` 证实医考帮发生已知 `JNI ERROR (app bug): weak global reference table overflow` 崩溃且时间戳与停点吻合时，自动从断点重启；
  - 遇答题卡长期停在「加载中」或题页统计未加载时，有限次数执行 `am force-stop` 重开续跑；
  - 用户执行 `Pause` 时写入本地 `watch-stop.flag` 与远端 `pause-<runId>`，同时中止采集与监看自动恢复。
- **不可变补采（Backfill）**：如需对已采题库补读全站统计、难度星级、更新时间等可见字段，必须以原版 JSONL 为不可变基线逐题比对（题干、选项、答案、解析与病例形状完全一致才允许合并写至独立目录），完成后执行全库一致性核验。

---

## 参考的 GitHub 开源项目

本方案之所以避开了抓包解密与 OCR 弯路，直接受益于 [`chat-export/002.md`](chat-export/002.md) 中对以下三个开源仓库的源码静态分析：

| 仓库 | 采集机制 | 对本项目的参考作用 |
| --- | --- | --- |
| [`zyh001/med-exam-kit`](https://github.com/zyh001/med-exam-kit)（`js/ykb.js`） | AutoX.js 无障碍读取控件 `.text()` | **核心参考**。贡献了医考帮页面控件选择器体系，以及按页签位置拆分「共用题干 / 子题题干」、多子题遍历与完整性校验的设计思路 |
| [`wjixiang/ykb_copyer`](https://github.com/wjixiang/ykb_copyer)（`crawler/ykb.js`） | Auto.js X 遍历控件树 | 证实仅靠读取界面控件文本即可完整拿到题干、选项、答案、考点与解析，主采集流程不依赖抓包解密或 OCR |
| [`huocy-ui/yikaobang-tiku`](https://github.com/huocy-ui/yikaobang-tiku) | 主采集脚本与 `ykb_copyer` 一致 | 提供了下游将 JSON 题库整理为 SQLite、支持全文检索与离线刷题的形态参考 |

---

## 已验证效果参照

以某住院医师规范化培训结业理论考核题库（医考帮 App `2.8.1.1` / `2.8.6.5`，MuMu Android 12，1080×1920）全库实测为准：

### 覆盖规模
- **章节与题量**：**50 / 50 章**全部完成，输出 **5,677 条**主 JSONL 记录，展开覆盖 **6,231 / 6,231** 个连续答题卡位置（与首页题量标签 100% 一致）：
  - 专业理论：24 章，4,395 个位置
  - 基本技能：9 章，668 个位置
  - 公共理论：17 章，1,168 个位置
- **题型分布**：`A1型题` 4,795、`A2型题` 629、`A3/A4型题` 183、`案例分析` 70（含 **248 组**连续多子题病例，展开 802 个子题位置；另 5 道跨题号关联题按原题号独立保存）。
- **总成功读取次数**：**9,597 次**（首次全库采集 6,231 + 含星级补采 3,331 + 仅补统计 35），原版 50 份 JSONL SHA-256 校验值全程不变。

### 字段实测覆盖率（共 6,231 个答题位置）

| 字段 | 非空/有效覆盖数 | 覆盖率 | 说明 |
| --- | ---: | ---: | --- |
| 题干、选项、答案、答案字母、标准解析 | 6,231 | 100.0% | 全库通过连续题号、选项连续性与答案归属校验 |
| 大纲要求（`outline`） | 6,231 | 100.0% | 含掌握/熟悉/了解层级 |
| 全站统计（`statistics`） | 6,231 | 100.0% | 含统计原文、全站作答次数、答对次数、正确率、收藏人数 |
| 解析更新时间（`updated`） | 4,327 | 69.4% | App 题页实际显示时记录 |
| 考点还原（`point`） | 3,599 | 57.8% | 题页仅显示编辑提示无正文时保留 `null` |
| 难度星级（`difficulty_stars`） | 3,331 | 53.5% | 内存像素采样 0–5 星；按需在补齐全部全站统计后提前终止星级补采 |
| 题目标签（`tags`） | 452 | 7.3% | 已过滤「点击为本题添加标签」占位项 |
| 纠错计数（`correction_count`） | 391 | 6.3% | 仅补采轮次采集 |
| 题源（`source`） | 243 | 3.9% | App 题页有标注时记录 |

> 本轮按需略过了评论正文、图题原图（如心电图图像）及后半程的难度星级；如需补充，可沿用同一套背题模式 + 内存/受控截图机制按章节增量扩展。

---

## 对话实录与演进记录

- **完整 AI 协作对话实录（4 段，Antigravity + Codex）**：[`chat-export/INDEX.md`](chat-export/INDEX.md)
  - [`001.md`](chat-export/001.md)：初始需求提出（拟用 ADB / minitouch / MITM）及 Antigravity 拒绝记录
  - [`002.md`](chat-export/002.md)：静态审查 3 个 GitHub 参考项目源码，确认无需解密与 OCR、转向 AutoX.js 无障碍直读
  - [`003.md`](chat-export/003.md)：MuMu + AutoX.js 单页与整章实测、批采架构开发、3 章验证与全库前 17 章推进
  - [`004.md`](chat-export/004.md)：全库 50 章 6,231 题收尾、全站统计补采、内存星标像素识别与最终一致性核验
- **技术演进与探路复盘**：[`PROCESS.md`](PROCESS.md) — 简要记录前期尝试 MITM 抓包、不同模型识别边界的过程、UIAutomator/OCR 弯路以及批采实战排错。

---

## 目录结构

```text
yikaobang-export/
├── README.md                  # 本文件（For Agents 实现规格、参考项目与效果参照）
├── PROCESS.md                 # 技术演进记录（含前期 MITM 试探、模型边界与批采排错）
├── chapters.example.json      # 章节目录输入格式示例
├── .gitignore                 # 隔离本地目录、采集 JSONL 与临时运行数据
├── chat-export/               # 完整 AI 协作对话实录（INDEX.md + 001.md..004.md）
└── scripts/                   # 参考实现（Windows PowerShell 7 + AutoX.js v7）
    ├── Invoke-AutoX.ps1       # 权限管理、启动/暂停、状态查询与校验导出
    ├── Watch-AutoX.ps1        # 全库无人值守监看、逐章导出与崩溃/弹窗自愈
    ├── Test-Backfill.ps1      # 补采不可变字段核验与全站统计成品发布
    ├── question.js            # 题页控件解析、多子题处理与长图选项回读
    ├── navigation.js          # 目录导航、答题卡背题筛选锁定与主翻页
    ├── backfill.js            # 不可变补采合并与内存级难度星标像素采样
    └── runner.js              # 原子落盘、连续性断点校验与节拍主循环
```

---

## 快速使用（参考脚本）

前置条件：Windows PowerShell 7+、`adb`、MuMu Android 12（已登录医考帮并停留在目标题库首页，安装 [AutoX.js v7 mini](https://github.com/aiselp/AutoX/releases/tag/v7.2.6)），并参照 [`chapters.example.json`](chapters.example.json) 在项目根目录准备你对应科目的 `chapters.json`。

```powershell
cd scripts

# 1. 查看已加载的章节目录
./Invoke-AutoX.ps1 List -Section 全部

# 2. 临时授予 AutoX.js 无障碍与存储权限
./Invoke-AutoX.ps1 Enable

# 3. 单章小样试跑（默认动作间隔 >= 2s，换章 >= 30s）
./Invoke-AutoX.ps1 Start -ChapterId 1000101 -MaxSlots 20
./Invoke-AutoX.ps1 Status
./Invoke-AutoX.ps1 Pause
./Invoke-AutoX.ps1 Pull -ChapterId 1000101

# 4. 全库无人值守运行（逐章导出 + 已知 JNI 崩溃自动续跑）
./Watch-AutoX.ps1 -Start -Resume

# 5. 对已采题库执行不可变可见字段补采与校验（可选 -WithoutStars 跳过星标采样）
./Watch-AutoX.ps1 -Backfill -Start -Resume
./Test-Backfill.ps1 -Partial
./Test-Backfill.ps1 -PublishStatistics

# 6. 结束后撤回 AutoX.js 临时权限
./Invoke-AutoX.ps1 Disable
```
