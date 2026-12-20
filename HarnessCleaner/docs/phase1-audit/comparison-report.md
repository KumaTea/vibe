# WorkBuddy + 豆包电脑版：Gemini vs. GPT 双盲独立分析对比与查漏补缺

- **对比日期**：2026-12-19
- **输入材料**：
  - Gemini 报告：`[REDACTED]`
  - GPT 报告：`[REDACTED]`
  - GPT 设计提案：`[REDACTED]`
- **阶段边界**：Phase 1.5 交叉核验完成，**暂未进入 Phase 2 编程构建**。

---

## 一、双方高度一致的核心结论（已双重证实）

1. **实时注册表盘点完全 1:1 吻合**：
   - **WorkBuddy (`5.13.2`)**：`HKCU` 下 **37 个扩展名**、10 个 ProgID（`WorkBuddy.{audio,doc,html,image,md,pdf,ppt,txt,xls,xmind}`），对应 `OpenWithProgids`、`WorkBuddy.Capabilities\FileAssociations`、`RegisteredApplications` 与 `Applications\WorkBuddy.exe\SupportedTypes`（含 `NoOpenWith=""`）。
   - **豆包 (`2.40.20`)**：`HKCU` 下 **31 个去重扩展名 / 34 条文件路由**（`.htm/.html/.webp` 双重挂靠）、9 个 ProgID（6 个文档类 `Doubao.{Word_,Excel_,CSV_,PPT_,Markdown_,Html_}` + 图片查看器 `Doubao.Image` 16 项 + 浏览器 `DoubaoHTM.<SUFFIX>` / `DoubaoPDF.<SUFFIX>` 9 项）+ 13 个浏览器 URL 协议。
   - 两者合并覆盖 **53 个去重扩展名 / 71 条 `ext → ProgID` 路由**。
2. **本机现状均无受保护默认应用被劫持**：
   - 本机 `Explorer\FileExts`（含 `UserChoice` / `UserChoiceLatest`）与 `UrlAssociations` 中，当前无任何项指向 WorkBuddy 或豆包；也无 `Run/RunOnce` 自启污染。
3. **保留项（清理红线）完全一致**：
   - 私有协议（`workbuddy://`、`buddy-app://`、`doubao://` + `DoubaoLinkRouter`、`doubaoapp://`）、`App Paths\Doubao.exe`、通知 COM/AUMID（`{B8A67BE8-...}`、`{7B0250C3-...}`）、`Applications\*.exe` 上的 `NoOpenWith=""`、系统 `UserChoice`/`UserChoiceLatest`、卸载信息与用户自建计划任务 `\PcLauncher-WorkBuddy`。
4. **WorkBuddy 核心防重触发机制完全一致**：
   - 双方独立提取出完全一致的 `officeFileAssociationsRepairMarker`（`v10:win32:5.13.2:...`）及 `skipped-current` 逻辑、`WorkBuddyShareTarget.msix` 自愈逻辑、`startupForceAutoUpdate` 优先级与 UI 隐藏开关 `ShowStartupForceAutoUpdateSetting`。

---

## 二、双方互补发现（查漏补缺核心清单）

### A. GPT 独有发现（弥补了 Gemini 的盲区，已二次核实）

| 发现项 | 证据位置 | 价值与影响 |
| :--- | :--- | :--- |
| **1. 豆包内置完整的 `UserChoice` Hash 伪造与 ACL 绕过代码** | `Doubao.dll` `0x128738cc` (`aha\saman\chrome\browser\utils\default_setting_utils_win.cc`)：`SetUserChoiceAndHash`、`ComputeHashFromString`、`ComputeMd5`、`RegRenameKey`、`RegDeleteKeyW UserChoice` | **极高风险情报**：豆包具备在 Win10/11（受 `UserChoiceLatest` 影响程度待测）绕过系统设置直接改写受保护默认应用的底层能力（类似 SetUserFTA 原理），远不止普通弹窗引导。 |
| **2. 豆包 6 类文档与系统项的精确安装/升级触发点** | `Doubao.dll` `0x1313659e` (`aha\saman\chrome\browser\utils\update_utils.cc`)：`UpdateDidSuccessSwitch` → `RegisterOfficeFileAssociationsAfterInstallOrUpdate` + `RefreshWindowsSystemItemsAfterInstallOrUpdate` | 直接解开了 Gemini 的 1 项 `[UNVERIFIED]`：6 类 Office/MD/HTML 与系统刷新明确挂钩于安装/升级完成后的启动参数分支。 |
| **3. WorkBuddy 远程服务 `WbXdeskSvc`** | `Win32_Service`：`WbXdeskSvc` (`Auto, Running`, `"[REDACTED]\.workbuddy\remote\Workbuddy Remote Service.exe"`) | Gemini 因仅按名称正则匹配 `workbuddy` 漏掉了该服务；清理工具必须将其列为保护依赖（不误停/不误删）。 |
| **4. 豆包输入法相关键 `HKCU\Software\DoubaoImeIdentity`** | 注册表 `HKCU\Software\DoubaoImeIdentity` | 名字含 `Doubao` 但归属未证实（疑为豆包输入法），清理规则**严禁**做宽泛前缀删除，必须白名单精确匹配。 |
| **5. WorkBuddy 真实运行日志与卸载脚本佐证** | `[REDACTED]\.workbuddy\logs\installer.log`、`main.log`、`update\update-20261219.log`、`native-stage-20261217.log`；`D:\Apps\WorkBuddy\share-target\scripts\{register,unregister}.ps1`；`main/sidecar-manager.js` 的 `DISABLE_AUTOUPDATER` | 证实 `installer.log` 会做安装期关联清理与 ShareTarget 注册，证实日志中 `hasShowSetting=false, source=product-base`。 |
| **6. 豆包更新管线细分** | `Doubao.dll` `silent_update_biz_impl.cc` / `manual_update_biz_impl.cc` / `force_update_biz_impl.cc`、`ForceUpdateModule` (`cloud_min_version`) | 补齐了豆包静默/手动/强更三路更新及最低版本锁定的结构证据。 |

### B. Gemini 独有发现（弥补了 GPT 的盲区）

| 发现项 | 证据位置 | 价值与影响 |
| :--- | :--- | :--- |
| **1. 豆包潜伏的右键菜单 COM Shell 扩展（GPT 漏检）** | `D:\Apps\Doubao\app\shellext.dll` + `shellextcore.dll`（导出 `DllRegisterServer`/`DllUnregisterServer`，写入 `*\shellex\ContextMenuHandlers\Doubao Context Menu` 与 `CLSID\...\InprocServer32`），受 `Doubao.dll` `shellext_handler.cc` 调度 | GPT 仅查了当前生效的 `*\shellex` 得出“无上下文菜单扩展”；实际上模块已随包下发，仅因本机云控 `enable_file_context_menu=false` 暂时休眠，一旦字节云端放量就会立即注入全文件右键菜单。二期必须预留扫描与清理能力。 |
| **2. 豆包真实云控配置文件 `Default\Remote_State`（139 KB，GPT 漏检）** | `[REDACTED]\AppData\Local\Doubao\User Data\Default\Remote_State`（含 `saman_image_viewer_config.enabled=true`、`saman_file_dragger_config.enable_file_context_menu=false`、`saman_default_browser_config_v2`、`manual/push_default_open_office_config`、`saman_update_address`） | GPT 只看了近乎空的 `cloud_config\cloud_config.json`，未能解释为何当前 `Doubao.Image` 生效而右键菜单休眠；`Remote_State` 直接给出了当前生效的全部云控开关真相。 |
| **3. 豆包 3 个内置自动更新关闭开关（GPT 判定未找到）** | `Doubao.dll` `0x129fa73d–0x129fa810` (`aha\saman\update\update.cc:CheckUpdateAllowed`)：`--disable-upgrade-auto-install`、环境变量 `VULCAN_UPDATE_DISALLOW_AUTO_UPDATE`、标记文件 `disallow_auto_update.flag` | GPT 报告称“未发现 CLI/环境变量/哨兵文件”；Gemini 已在二进制中定位到全部三个原生开关（仅 `disallow_auto_update.flag` 精确目录尚待确认）。 |
| **4. WorkBuddy `startupForceAutoUpdate` 精确落盘位置** | `main/server.js` `AppConfigService` 白名单 `Zg` → `[REDACTED]\.workbuddy\app\app-config.json` | 明确了用户设置 `startupForceAutoUpdate` 写入的是 `app\app-config.json` 而非 `settings.json`。 |

---

## 三、设计哲学与二期架构分歧点（需你在进入 Phase 2 前拍板）

两份分析在工程取舍上有 **4 个有意思的分歧**，正好决定了 Phase 2 的软件形态：

| 议题 | GPT 提案偏向（极度保守/审计级） | Gemini 观点（实用平衡/贴合日常工作流） | 建议决策方向 |
| :--- | :--- | :--- | :--- |
| **1. 技术栈与界面形态** | **C# + WinForms（`.NET Framework 4.8`）单文件便携 GUI**（首屏仅扫描、无常驻）；缺点是本机缺 `.NET SDK`（用系统 `csc.exe` 受限于 C# 5），且 WinForms 视觉偏传统。 | 对比 `.NET 4.8`（WPF/WinForms）、`.NET 8/10`（本机有 Runtime 无 SDK）、PowerShell（本机零编译可直接运行测试）。 | 若优先**本机马上能跑且轻量透明**，可先用 **C# `.NET Framework 4.8`（可用 `csc.exe` 编译验证或写 SDK 项目）** 或 **PowerShell 模块化脚本**；若优先现代 UI 与发给他人免装环境，`.NET 4.8` WPF/WinForms 仍是最佳分发边界。 |
| **2. 清理深度（仅删值 vs 同步清 ProgID/Capabilities）** | **首版仅做“删值”（`OpenWithProgids` / `FileAssociations` / `SupportedTypes`），禁止删树**；防止误删共享父键或未解除引用的 ProgID（例如浏览器 `DoubaoHTM.*` 仍被 URL 协议引用）。 | 认同 **严禁删除共享父键和仍在用的 `DoubaoHTM.*`**；但对于确认仅服务于被清扩展名的孤立节点（如 `WorkBuddy.Capabilities`、`Doubao.Word_` 等），在引用检查通过后可提供二档“深度清理”，避免“打开方式/默认应用”列表残留空壳。 | **采纳 GPT 的引用图防误删原则**：默认一档“安全精简清理（只清关联值，保留无害结构）”，可选二档“深度清理无引用 ProgID/Capabilities（严格排除被 URLAssociations 引用的 `DoubaoHTM.*`）”。 |
| **3. WorkBuddy `officeFileAssociationsRepairMarker` 策略** | **只保留已匹配的标记，严禁伪造/写入标记**（理由：若清理发生在启动之后，原标记本就匹配当前版本；若新版本改了 schema 伪造易出错）。 | 若用户在**更新后、首次打开 WorkBuddy 前**执行清理，原标记还是旧版本号，不刷新标记则启动会立刻重写全部 37 项；而从 `app.asar` 动态解析 `y` 版本号和白名单即可准确生成标记。 | **支持两种模式**：日常“更新并启动过一次后再清理”只需保留现有标记；若要“更新完未启动先防关联”，可提供显式“刷新当前版本标记（从 `app.asar` 读取而非硬编码）”选项。 |
| **4. 备份与回滚机制** | 设计了一套**事务日志式回滚（Journal + 精确前后镜像字节比对 + 防覆盖第三方新改动）**，远超普通 `.reg` 导出。 | 非常值得采纳！比导出 `.reg` 安全得多（`.reg` 无法表达“原本不存在的键回滚时需删除”，也无法检测回滚前是否被其他软件改过）。 | **强烈采纳 GPT 的结构化 JSON Journal（含精确值类型/空值/缺失态 + 回滚前并发漂移校验）**。 |

---

## 四、合并后仍待确认的精简 `[UNVERIFIED]` 清单

1. **豆包普通重启复活范围**：清理 `Doubao.Image`、6 类文档（`Doubao.Word_` 等）与 `DoubaoHTM/PDF` 后，**不升级仅普通重启豆包**，是否只有 `Doubao.Image` 会立刻复活，还是 6 类文档/浏览器项也会自愈？
2. **豆包 `shellext.dll` 激活态细节**：其注册的精确 CLSID GUID（需从 `shellext.dll` 反汇编或注册实验获取），以便在规则中精准识别。
3. **WorkBuddy 旧版 NSIS 安装包残余逻辑**：若未来发生回退走 `@genieworkbuddy-desktop-updater\installer.exe` 而非版本化 zip，安装器脚本是否仍写旧式关联或 `Markdown_backup`。
4. **若未来开启可选禁更新功能**：豆包 `disallow_auto_update.flag` 的精确路径（安装目录 vs `User Data`）及 `VULCAN_UPDATE_DISALLOW_AUTO_UPDATE` 实测效果；WorkBuddy `app-config.json` 的 `startupForceAutoUpdate: false` 对后台静默检查的实际覆盖范围。

---

## 五、三方查漏补缺：对照 `WorkBuddyGuard v2.2.0` 的核验结果

对本机旧工具 `F:\Downloads\WorkBuddyGuard\WorkBuddyGuard.exe`（v2.2.0，.NET Framework 4.8 WPF，未加壳未混淆）的 `#US` 用户字符串堆与 `state.json` 做了静态只读核验，发现 5 项高价值情报：

1. **证实旧工具已在 WorkBuddy `5.13.2` 上发生格式漂移（验证了“不伪造 marker”决策的正确性）**：
   - `WorkBuddyGuard v2.2.0` 的 marker 解析正则仅有 **8 段**（无 `<windowsIconRoot>` 字段），且只认旧布局 `resources\app.asar`，导致其 `state.json` 记录为 `"asarStamp": "missing"`、`"asarAppVersion": "5.11.3"`。
   - WorkBuddy `5.13.2` 已升级为版本化目录布局 `versions\5.13.2\resources\app.asar`，marker 变为 **9 段**（新增 `<windowsIconRoot>`）。强行硬编码伪造 marker 极易随上游版本失效，因此 **GPT 的“保留已匹配 marker + 失配告警、不伪造”方案在长期稳定性上明显胜出**。
2. **历史遗留字段 `Markdown_backup`（WorkBuddy 5.8–5.11.x 遗留）**：
   - 旧版 WorkBuddy 抢占 `.md` 时曾在 `HKCU\Software\Classes\.md` 写入 `Markdown_backup` 备份原 ProgID。本机 `5.13.2` 已无此项，但二期扫描器应纳入检测（仅报告，若检测到 `.md` 默认值仍指向 `WorkBuddy.*` 则提示用户手动核验或走安全默认应用设置）。
3. **运行中进程冲突提示**：
   - `WorkBuddyGuard` 在操作前会检测运行中的目标进程并提醒“退出时可能把内存中的 `settings.json` 写回”。二期工具应在执行写操作前检测 `WorkBuddy.exe` / `WorkBuddy-app.exe` / `Doubao.exe` 是否在运行，给出阻断或明确警示（绝不自动强杀进程）。
4. **右键菜单全面只读扫描清单（9 个标准位置）**：
   - `Software\Classes\*\shell`、`*\shellex\ContextMenuHandlers`、`Directory\shell`、`Directory\Background\shell`、`Directory\shellex\ContextMenuHandlers`、`Folder\shell`、`Drive\shell`、`DesktopBackground\Shell`、`AllFilesystemObjects\shell`。
   - 对豆包潜伏的 `shellext.dll`（`*\shellex\ContextMenuHandlers\Doubao Context Menu`）及未来版本可能新增的右键项非常有价值，纳入二期只读扫描范围。
5. **更新阻断参考（仅作记录，二期默认不启用）**：
   - 旧工具通过设置用户环境变量 `WORKBUDDY_UPDATE_URL = http://127.0.0.1:1/workbuddy-update-blocked` + 修改 `app-config.json` `startupForceAutoUpdate = false` 阻断更新。按用户已锁定需求，二期默认完全保留两款软件的自动更新功能，不做任何更新阻断写入。

