# WorkBuddy & 豆包电脑版（Doubao）系统污染与更新行为独立取证分析（Gemini）

- **分析日期**：2026-12-19
- **分析方式**：100% 纯静态只读分析（未执行目标程序、未修改系统注册表或配置、未参考第三方清理工具）
- **分析对象**：
  1. **WorkBuddy**：`D:\Apps\WorkBuddy`（当前激活版本 `5.13.2`，Electron `37.10.3-47`，版本化目录布局 `versions\5.13.2`）
  2. **豆包电脑版（Doubao）**：`D:\Apps\Doubao`（当前版本 `2.40.20`，自研 Chromium `147.0.7727.149` + Lark/Samantha 架构）

---

## 一、全局对比总览（核心结论先行）

| 维度 | WorkBuddy (`5.13.2`) | 豆包电脑版 (`2.40.20`) |
| :--- | :--- | :--- |
| **底层架构** | Electron (`app.asar` + 薄壳启动器 `WorkBuddy.exe` + 版本目录 `versions\<ver>`) | 原生 C++ Chromium 分支 (`Doubao.dll` 342MB + `liblark.dll` 197MB) |
| **已实测写入的扩展名总数** | **37 个**（10 个 ProgID，全在 `HKCU`） | **31 个去重扩展名**（9 个 ProgID：6 个文档类 + 1 个图片查看器 16 项 + 2 个浏览器类 9 项，全在 `HKCU`）+ **13 个 URL 协议** |
| **右键菜单 / Shell 扩展** | **无传统 `*\shellex` COM**；但会自愈注册 **MSIX `WorkBuddyShareTarget`**（声明 `SupportsAnyFileType`，出现在 Windows 分享菜单） | 内置 **`shellext.dll` + `shellextcore.dll`**（传统 `HKCU\Software\Classes\*\shellex\ContextMenuHandlers\Doubao Context Menu`），目前受云控 `enable_file_context_menu=false` 休眠，一旦云端开启即动态 `DllRegisterServer` |
| **静默抢占默认应用** | `5.13.2` 在 **Win11（Build ≥ 22000）已主动放弃静默写入默认应用**并主动删除 `AllowSilentDefaultTakeOver`；但 **Win10** 仍支持静默尝试，且若 `settings.json` 存在历史 `windowsDefaultOpenFallbackClaims` 仍会在注册时补写默认键 | 实测未篡改 `UserChoice`；但具备 `DefaultBrowserModule` 弹窗推默认浏览器、以及云控 `push_default_open_office_config` / `ImageViewerModule::SetAsDefaultImageViewer` 引导机制 |
| **核心重触发时机** | **每次启动 `PostReady` 阶段**检查 `settings.json` 中的 `officeFileAssociationsRepairMarker`（含版本号/图标目录/`WorkBuddy.exe` mtime/扩展名表），版本升级或标记失效即全量重写；`WorkBuddyShareTarget.msix` 亦在启动和更新时自愈 | 1) **图片查看器 `Doubao.Image`** 在每次启动 `ImageViewerModule::Initialize` / 云控刷新时按 `saman_image_viewer_config.enabled` 重注册；2) **文档类与浏览器类** 由 `chrome\installer\util\shell_util.cc` 在安装/升级/浏览器注册路径写入（启动期是否每次补写 `[UNVERIFIED]`）；3) **`shellext.dll`** 随 `FileDragger` 云控动态注册 |
| **无侵入阻止重触发能力** | **极高**：只需按精确算法提前写入 `officeFileAssociationsRepairMarker`（`v10:...`）到 `[REDACTED]\.workbuddy\settings.json`，WorkBuddy 启动即返回 `skipped-current` 完全跳过写注册表（需在每次升级后随新版本号刷新） | **中（差异大）**：无统一本地跳过标记。文档/浏览器类升级后重清即可；图片查看器 `Doubao.Image` 每次启动读云控 `Remote_State`（`saman_image_viewer_config.enabled`）重注册，纯删注册表会在下次启动复活（除非云控覆写或注册表只读/ACL 拦截，需二期验证） |
| **自动更新与禁用开关** | 配置 `[REDACTED]\.workbuddy\app\app-config.json` 的 `startupForceAutoUpdate: false`（优先级最高，但 UI 开关受远程特性 `ShowStartupForceAutoUpdateSetting` 隐藏）；使用 `WorkBuddyUpdateService.exe` + 版本化 zip | 存在 **3 个内置关闭开关**（`aha\saman\update\update.cc:CheckUpdateAllowed`）：命令行 `--disable-upgrade-auto-install`、环境变量 `VULCAN_UPDATE_DISALLOW_AUTO_UPDATE`、标记文件 `disallow_auto_update.flag` |

---

## 二、WorkBuddy (`5.13.2`) 深度取证分析

### 2.1 安装布局与核心文件
- **安装根**：`D:\Apps\WorkBuddy`
  - `WorkBuddy.exe`（545 KB，原生启动器薄壳，按 `activation.record` 启动目标版本）
  - `activation.record`：`WB-ACTIVATION-1 / 5 / healthy / 5.13.2`
  - `versions\5.13.2\WorkBuddy-app.exe`（Electron 主程序）
  - `versions\5.13.2\resources\app.asar`（198 MB，所有核心 JS 逻辑未混淆，位于 `main/`）
  - `versions\5.13.2\resources\file-icons\*.ico`（10 个图标：`audio/doc/html/image/md/pdf/ppt/txt/xls/xmind.ico`）
  - `RepairApp.exe`（.NET 4.6.2 诊断修复工具，仅做目录/完整性/崩溃修复，不负责文件关联）
  - `WorkBuddyUpdateService.exe`（原生更新服务，命名管道 `\\.\pipe\WorkBuddy.UpdateService`）
  - `WorkBuddyShareTarget.msix` + `share-target\WorkBuddyShareTarget.exe`（Windows 分享目标稀疏包）
- **用户配置与缓存目录**：
  - 核心配置目录：`[REDACTED]\.workbuddy\`（受环境变量 `WORKBUDDY_CONFIG_DIR` / `CODEBUDDY_CONFIG_DIR` 覆盖，见 `main/protocol.js`）
    - `[REDACTED]\.workbuddy\settings.json`（含 `officeFileAssociationsRepairMarker`、`officeMarkdownDefaultClaimAttempted`、`windowsDefaultOpenFallbackClaims`）
    - `[REDACTED]\.workbuddy\app\app-config.json`（`AppConfigService` 持久化，`startupForceAutoUpdate` 在白名单 `Zg` 内）
  - 更新包缓存：
    - `[REDACTED]\AppData\Local\Temp\workbuddy-update-x64-workbuddy\versioned-x64\WorkBuddy-Versioned-*.zip`（新版版本化增量/全量 zip，每个约 580 MB，实测残留 `5.13.1` 与 `5.13.2` 两份共 ~1.16 GB）
    - `[REDACTED]\AppData\Local\@genieworkbuddy-desktop-updater\installer.exe`（旧版/回退 NSIS 安装包，469 MB）
  - **排查排除项**：计划任务 `\PcLauncher-WorkBuddy` 实测指向用户自建的 `[REDACTED]`，**非 WorkBuddy 创建**。

### 2.2 文件关联与打开方式写入机制（精确源码级证据）
核心代码位于 `D:\Apps\WorkBuddy\versions\5.13.2\resources\app.asar` 内：
- `main/main-bootstrap.js`：`repairOfficeFileAssociationsStep()`，注册在启动流水线 `StartupPhase.PostReady`（每次打包版启动必跑）。
- `main/office-os-open-whitelist.js`：定义了 **10 组、共 37 个扩展名**：
  - `WorkBuddy.doc` (8): `.doc`, `.dot`, `.wps`, `.wpt`, `.docx`, `.dotx`, `.docm`, `.dotm`
  - `WorkBuddy.xls` (7): `.xls`, `.xlt`, `.xlsx`, `.xltx`, `.xlsm`, `.xltm`, `.csv`
  - `WorkBuddy.ppt` (6): `.ppt`, `.pptx`, `.pptm`, `.potx`, `.potm`, `.pot`
  - `WorkBuddy.pdf` (1): `.pdf`
  - `WorkBuddy.md` (1): `.md`
  - `WorkBuddy.html` (3): `.html`, `.mhtml`, `.mht`
  - `WorkBuddy.txt` (1): `.txt`
  - `WorkBuddy.image` (5): `.jpg`, `.jpeg`, `.png`, `.webp`, `.svg`
  - `WorkBuddy.audio` (4): `.wav`, `.aac`, `.mp3`, `.m4a`
  - `WorkBuddy.xmind` (1): `.xmind`
- `main/office-file-association-repair.js` (`buildWindowsRegistryOps`)：优先通过 `koffi` 调用原生 `Advapi32.dll`（`RegSetKeyValueW`/`RegDeleteKeyValueW`/`RegDeleteTreeW`），失败时回退 `reg.exe`，写入以下 `HKCU` 项（若检测到 `HKLM\Software\RegisteredApplications\WorkBuddy` 存在，则会改为删除 `HKCU` 下的 `RegisteredApplications` 与 `WorkBuddy.Capabilities`，避免重复）：
  1. `HKCU\Software\Classes\Applications\WorkBuddy.exe`：写 `NoOpenWith=""`，重建 `SupportedTypes\.<ext>=""`（37 项），写 `shell\open\command = "D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"`
  2. `HKCU\Software\Classes\WorkBuddy.Capabilities`：写 `ApplicationName=WorkBuddy`、`ApplicationDescription=WorkBuddy`、`FileAssociations\.<ext>=WorkBuddy.<icon>`（37 项）
  3. `HKCU\Software\RegisteredApplications`：写 `WorkBuddy = Software\Classes\WorkBuddy.Capabilities`
  4. 10 个 ProgID `HKCU\Software\Classes\WorkBuddy.{audio,doc,html,image,md,pdf,ppt,txt,xls,xmind}`：默认值 `WorkBuddy Document`，`DefaultIcon` 指向 `versions\<ver>\resources\file-icons\<icon>.ico,0`，`shell\open\command` 指向启动器，并主动删除 `AllowSilentDefaultTakeOver`
  5. 37 个扩展名的 `HKCU\Software\Classes\.<ext>\OpenWithProgids`：写入 `WorkBuddy.<icon> = ""`
  6. 附带系统自动生成的提示缓存：`HKCU\Software\Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts` 中产生 `WorkBuddy.<icon>_.<ext> = 0`（实测 12 项）
- **保留协议（非污染，清理时建议保留）**：
  - `HKCU\Software\Classes\workbuddy` (`URL:workbuddy`)
  - `HKCU\Software\Classes\buddy-app` (`"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"`)

### 2.3 防重触发核心：`officeFileAssociationsRepairMarker` 精确算法
`main/office-file-association-repair.js` 在执行注册表操作前，先计算目标标记并与 `[REDACTED]\.workbuddy\settings.json` 中的 `officeFileAssociationsRepairMarker` 精确字符串比对；**相等则直接返回 `skipped-current`**。
- 实测格式（版本号 `y = 10`）：
  ```text
  v10:win32:<appVersion>:<executablePath>:<windowsIconRoot>:<registeredApplicationName>:<machine|user>:<installMtime>:<sorted_exts_without_dot>
  ```
- 本机实测值：
  ```text
  v10:win32:5.13.2:D:\Apps\WorkBuddy\WorkBuddy.exe:D:\Apps\WorkBuddy\versions\5.13.2:WorkBuddy:user:1796234242000:aac,csv,doc,docm,docx,dot,dotm,dotx,html,jpeg,jpg,m4a,md,mht,mhtml,mp3,pdf,png,pot,potm,potx,ppt,pptm,pptx,svg,txt,wav,webp,wps,wpt,xls,xlsm,xlsx,xlt,xltm,xltx,xmind
  ```
- **关键坑点**：
  1. `installMtime` 取自 `fs.stat(executablePath).mtimeMs`（毫秒时间戳，对象是外层薄壳 `D:\Apps\WorkBuddy\WorkBuddy.exe`，不是 `versions\...\WorkBuddy-app.exe`）。
  2. 每次版本升级，`<appVersion>` 与 `<windowsIconRoot>`（以及可能变化的扩展名表或 `v10` 前缀）都会变化，因此标记会自然失效并在下次启动时重新注册。**净化工具可以从 `D:\Apps\WorkBuddy\versions\<ver>\resources\app.asar` 动态读取 `office-os-open-whitelist.js` 与 `y` 版本号**，从而天然应对后续版本新增扩展名或 marker 版本升级！
  3. 同步需要清理 `settings.json` 中的 `windowsDefaultOpenFallbackClaims`（若存在）和 `officeFileAssociationsRepairRetry`，防止回退恢复默认应用。

### 2.4 默认应用劫持现状（5.13.2 变化）
- `main/default-open-handler.win32.js` 显示：在 Windows 11（`build >= 22000`）上，`trySetAsDefaultSilently` 会直接返回 `unsupported` 并引导 `ms-settings:defaultapps?registeredAppUser=WorkBuddy`，不再静默改写 `HKCU\Software\Classes\.md` 默认值；但在 Windows 10 上仍会尝试静默写入 `HKCU\Software\Classes\.<ext>` 默认值并记录到 `windowsDefaultOpenFallbackClaims`。
- 本机 `settings.json` 中仍有 `officeMarkdownDefaultClaimAttempted: true`（历史版本残留），而当前 `.md` 的 `UserChoiceLatest` 已被用户正常设为 `VSCode.md`。
- `[UNVERIFIED]` 旧版全量 NSIS 安装包（`[REDACTED]\AppData\Local\@genieworkbuddy-desktop-updater\installer.exe`）内部 NSIS 脚本在全新安装/回退安装阶段是否仍存在独立的注册表写入逻辑（未解包验证）。

### 2.5 隐藏的 Windows 分享菜单自愈：`WorkBuddyShareTarget.msix`
- `main/registrar.js`（`ensureWinShareTargetRegistered`）在启动及 Windows 更新时运行：检查 `Get-AppxPackage -Name 'WorkBuddyShareTarget'`，若未安装或版本与 `appVersion` 不符，自动以 PowerShell 调用 `Add-AppxPackage -Path '...\WorkBuddyShareTarget.msix' -ExternalLocation 'D:\Apps\WorkBuddy'` 自愈重装。
- 其 `AppxManifest.xml` 注释明确写明：为了绕过微信等第三方宿主的枚举过滤，故意放宽为 `<uap:SupportsAnyFileType />` + `StorageItems/Text/URI/Bitmap`，导致系统“共享”菜单对所有文件类型都出现 WorkBuddy。
- 若仅执行 `Remove-AppxPackage`，下次启动 WorkBuddy 会自愈重装（除非同时移除/重命名 `WorkBuddyShareTarget.msix`，但不建议破坏安装目录完整性，应在二期设计中列为可选/提示项）。

### 2.6 自动更新机制（按需求：默认清理不关闭，仅作取证与可选控制）
- `main/main-bootstrap.js` (`readStartupForceAutoUpdateEnabled`) 读取优先级：
  1. `userSetting`：`[REDACTED]\.workbuddy\app\app-config.json` 中的 `startupForceAutoUpdate`（布尔值）
  2. `remoteFeature`：远程特性 `StartupForceAutoUpdateDefault`
  3. `cachedSystemDefault`：`app-config.json` 中的 `startupForceAutoUpdateSystemDefault`
  4. `productBase`：内置产品配置 `updates.startupForceAutoUpdate`
  5. 硬编码兜底：`true`
- UI 设置项是否展示受远程特性 `ShowStartupForceAutoUpdateSetting` 控制。
- `main/startup-force-auto-decision.js` 决定了启动期强制更新弹窗/下载逻辑，但若用户希望保留自动更新，**清理工具默认完全不碰 `app-config.json` 与更新环境变量**。

---

## 三、豆包电脑版（Doubao `2.40.20`）深度取证分析

### 3.1 安装布局与核心文件
- **安装根**：`D:\Apps\Doubao`
  - 外层：`Doubao.exe`（1.69 MB Launcher）、`Doubao.ini`（内容仅 `app`）、`uninstall.exe`（2.31 MB，暴露完整卸载清理清单）
  - 内层 `D:\Apps\Doubao\app\`：
    - `Doubao.exe`（5.31 MB，原始名 `samantha.exe`，Chromium `147.0.7727.149`）
    - `Doubao.dll`（342 MB，核心业务与注册表逻辑所在）
    - `shellext.dll`（501 KB）+ `shellextcore.dll`（799 KB）：右键菜单 COM Shell 扩展
    - `update.exe`（2.68 MB）、`repair.exe`（5.17 MB）、`DoubaoLinkRouter.exe`（2.95 MB）、`ghelper.exe`（4.16 MB）、`ttdaemon.exe`、`file_utils_host.exe`、`file_search_host.exe`
    - 专用文件图标：`icon_file-{word,excel,ppt,csv}-v2_colorful.ico`、`doubao-markdown.ico`、`doubao-code.ico`、`image_viewer_icon.png`
- **用户数据目录**：
  - `[REDACTED]\AppData\Local\Doubao\User Data\`
    - `Local State`、`saman_update_info`、`saman_app_state`、`repair\record.json`
    - `Default\Preferences`、`Default\Remote_State`（139 KB，完整云控开关表！）、`Default\Remote_State_Aha_Chromium`
  - `[REDACTED]\AppData\Local\DoubaoLinkRouter\bin\2.40.20\DoubaoLinkRouter.exe`（被 `doubao://` 协议调用）
  - `[REDACTED]\AppData\Roaming\Doubao\public_config.json`（划词 `text_picker` 配置）

### 3.2 注册表污染全景（3 大独立体系，共 417 条命中中的绝大多数）

豆包在 `HKCU` 注册了 **三套彼此独立** 的文件/协议关联体系：

#### 体系 A：Chromium 派生“豆包浏览器”注册（`chrome\installer\util\shell_util.cc`）
使用 Chromium 标准每用户 26 位 Base32 后缀（本机为 `EXAMPLE234567234567234567A`，不同用户/SID 不同，**清理工具必须动态前缀匹配 `DoubaoHTM.*` / `DoubaoPDF.*` / `Doubao.*`**）：
- `HKCU\Software\RegisteredApplications`：`Doubao.<SUFFIX> = Software\Clients\StartMenuInternet\Doubao.<SUFFIX>\Capabilities`
- `HKCU\Software\Clients\StartMenuInternet\Doubao.<SUFFIX>\Capabilities`（显示名：`豆包浏览器`）：
  - **FileAssociations (9 项)**：`.htm`, `.html`, `.mhtml`, `.shtml`, `.svg`, `.xht`, `.xhtml`, `.webp` → `DoubaoHTM.<SUFFIX>`；`.pdf` → `DoubaoPDF.<SUFFIX>`
  - **URLAssociations (13 项)**：`http`, `https`, `irc`, `mailto`, `mms`, `news`, `nntp`, `sms`, `smsto`, `snews`, `tel`, `urn`, `webcal` → `DoubaoHTM.<SUFFIX>`
- `HKCU\Software\Classes\DoubaoHTM.<SUFFIX>` 与 `DoubaoPDF.<SUFFIX>`
- 9 个扩展名的 `HKCU\Software\Classes\.<ext>\OpenWithProgids`
- `HKCU\Software\Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts`：`DoubaoHTM.<SUFFIX>_http/https`

#### 体系 B：豆包文档类 `AppProtocolHandlers`（`chrome\installer\util\shell_util.cc` 定制扩展）
在 `HKCU\Software\Doubao\AppProtocolHandlers\` 下注册了 **6 个独立应用能力**，并全部挂进 `HKCU\Software\RegisteredApplications`：
1. `Doubao.Word_` → `.doc`, `.docx`
2. `Doubao.Excel_` → `.xls`, `.xlsx`
3. `Doubao.CSV_` → `.csv`
4. `Doubao.PPT_` → `.pptx`
5. `Doubao.Markdown_` → `.md`
6. `Doubao.Html_` → `.htm`, `.html`

每个均同步写入：
- `HKCU\Software\RegisteredApplications` :: `<ProgID> = Software\Doubao\AppProtocolHandlers\<ProgID>\Capabilities`
- `HKCU\Software\Doubao\AppProtocolHandlers\<ProgID>\Capabilities\FileAssociations`
- `HKCU\Software\Classes\<ProgID>`（`ApplicationName=豆包`、`DefaultIcon`、`shell\open\command = "D:\Apps\Doubao\app\Doubao.exe" --single-argument %1`）
- `HKCU\Software\Classes\.<ext>\OpenWithProgids` :: `<ProgID> = ""`

#### 体系 C：豆包图片查看器 `Doubao.Image`（`aha\saman\chrome\browser\module\image_viewer\image_viewer_module.cc` & `image_viewer_utils.cc`）
- **独立运行时模块**：每次启动 `saman::ImageViewerModule::Initialize` / `OnProfileUpdated` / `InitCloudConfig` 读取云控 `Remote_State` 中的 `saman_image_viewer_config.enabled`（当前 `true`），自动调用 `RegisterImageViewerFileAssociation`！
- 注册 **16 个图片扩展名**：`.jpg`, `.jpeg`, `.jpe`, `.jfif`, `.png`, `.apng`, `.webp`, `.web`, `.gif`, `.avif`, `.avifs`, `.bmp`, `.dib`, `.rle`, `.ico`, `.cur`
- 写入位置：
  - `HKCU\Software\RegisteredApplications` :: `Doubao.Image = Software\Doubao\AppProtocolHandlers\Doubao.Image\Capabilities`
  - `HKCU\Software\Doubao\AppProtocolHandlers\Doubao.Image\Capabilities`（显示名：`豆包图片查看器`）
  - `HKCU\Software\Classes\Doubao.Image`（启动命令：`"D:\Apps\Doubao\app\Doubao.exe" --image-viewer-file="%1"`）
  - 16 个扩展名的 `HKCU\Software\Classes\.<ext>\OpenWithProgids` :: `Doubao.Image = ""`
  - `ApplicationAssociationToasts` :: `Doubao.Image_.png = 0`

#### 其他豆包注册项（需区分“辅助/污染”与“程序正常运行依赖”）
- `HKCU\Software\Classes\Applications\Doubao.exe`：含 `NoOpenWith=""`（用于隐藏裸 `Doubao.exe`、改用上述 8 个中文能力名显示；清理打开方式后建议保留 `NoOpenWith=""` 或清理完整避免裸项冒出）
- `HKCU\Software\Microsoft\Windows\CurrentVersion\App Paths\Doubao.exe` → `D:\Apps\Doubao\app\Doubao.exe`（不影响打开方式，可保留）
- **保留协议与通知（非污染，不应清理）**：
  - `HKCU\Software\Classes\doubao`（指向 `DoubaoLinkRouter.exe`）
  - `HKCU\Software\Classes\doubaoapp`（指向 `Doubao.exe -- --open-url="%1"`）
  - `HKCU\Software\Classes\CLSID\{B8A67BE8-83D6-4C54-8891-BF0FD45B905D}`（Windows 通知激活）
  - `HKCU\Software\Classes\AppUserModelId\...`

### 3.3 潜伏的右键菜单 COM Shell 扩展（`shellext.dll` / `shellextcore.dll`）
- 源码证据：`aha\saman\chrome\browser\module\file_dragger\win\shellext_handler.cc`（在 `Doubao.dll` 内）+ `D:\Apps\Doubao\app\shellext.dll` + `shellextcore.dll`。
- 机制：由云控 `Remote_State` 的 `saman_file_dragger_config.enable_file_context_menu` 控制（**当前本机为 `false`**，因此本机 `*\shellex\ContextMenuHandlers` 暂未出现豆包项）。
- 一旦云端开启，豆包会在启动时复制 `shellext.dll`/`shellextcore.dll` 并调用 `DllRegisterServer`，写入：
  - `HKCU\Software\Classes\*\shellex\ContextMenuHandlers\Doubao Context Menu`（具体键名或随品牌变化）
  - `HKCU\Software\Classes\CLSID\{...}\InprocServer32` 与 `ShellEx\MayChangeDefaultMenu`
  - 向所有文件右键菜单注入 “Ask Doubao / 问豆包”、“Use Doubao to extract text / 提取文本”、“Use Doubao AI Reading Companion / AI 伴读”（参数 `--cc_file_path="..."`）。
- 净化工具应提前支持扫描并清理 `HKCU\Software\Classes\*\shellex\ContextMenuHandlers` 中指向 `Doubao` / `shellext.dll` 的 CLSID 及键（或调用 `DllUnregisterServer`）。

### 3.4 豆包重触发时机与防复活难点
1. **`Doubao.Image`（已证实每次启动重触发）**：`ImageViewerModule::Initialize` 在启动及 Profile 更新时根据云控 `saman_image_viewer_config.enabled` 调用 `RegisterImageViewerFileAssociation`。
   - `[UNVERIFIED]` 仅靠修改 `Remote_State` 是否会被启动后联网拉取的云控立刻覆盖（`RemoteStateStore::ApplyRemoteStateUpdateCompatibleWithAB` 存在 `kDisableCloudConfig` 和本地 override 逻辑，但 `SetOverrideState` 似乎有权限校验 `No permission to set local override state`）。
2. **文档类（`Doubao.Word_` 等 6 类）与浏览器类（`DoubaoHTM`/`DoubaoPDF`）**：
   - 安装/升级时由 `shell_util.cc` / `update.exe` 写入；
   - `[UNVERIFIED]` 普通启动（非升级）时是否也会检测缺失并补写这 7 类（需在二期前或实测时通过只读对比启动前后快照确认）。
3. **默认浏览器策略**：`DefaultBrowserModule` 支持 Chromium 策略检查 `DefaultBrowserIsDisabledByPolicy`（对应 `SOFTWARE\Policies\Chromium` 或 `Doubao` 的 `DefaultBrowserSettingEnabled=0`，`[UNVERIFIED]` 精确策略路径）。

### 3.5 豆包自动更新机制（按需求：仅作取证与可选控制）
- 由 `aha\saman\update\update.cc` + `saman_update_controller.cc` + `update.exe` + `[REDACTED]\AppData\Local\Doubao\User Data\saman_update_info` + 云控 `saman_update_address`（含 `force_version`、`win_x64_url` `.tar.zst`）驱动。
- 内置 3 种阻断开关（`CheckUpdateAllowed`）：
  1. 命令行参数：`--disable-upgrade-auto-install`
  2. 环境变量：`VULCAN_UPDATE_DISALLOW_AUTO_UPDATE`（设任意非空/真值即跳过）
  3. 标记文件：`disallow_auto_update.flag`（`[UNVERIFIED]` 精确所在目录：大概率在 `D:\Apps\Doubao\app\` 或 `User Data\`，需确认）

---

## 四、统一净化工具的前期设计启示（留待比对后进入二期）

1. **两个软件存在本质差异，不能一刀切**：
   - **WorkBuddy** 有清晰的本地跳过标记（`settings.json` 中的 `officeFileAssociationsRepairMarker`），**清理 + 动态算标记写回**即可在版本内 100% 彻底免疫，直到下次版本升级；此外可选清理 `WorkBuddyShareTarget` MSIX 与 `Temp\workbuddy-update-x64-workbuddy` 的 GB 级残余安装包。
   - **豆包** 没有单一跳过标记，且拆分为 **浏览器（含动态 SID 后缀）+ 6 类文档 + 16 项图片查看器 + 潜伏 `shellext.dll` 右键菜单** 四路来源；其中 `Doubao.Image` 已确认在启动期受云控重注册，因此除清理外，需要验证“启动后哪些会复活”以及是否用规则化扫描 + 一键重清（或只读/最小权限拦截）应对。
2. **清理时必须避开的误伤红线**：
   - 严禁删除两者的自定义 URL 协议（`workbuddy://`, `buddy-app://`, `doubao://`, `doubaoapp://`）、`Uninstall` 项、Toast `CLSID`、`AppUserModelId`。
   - 严禁盲删 `HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.<ext>\UserChoice` / `UserChoiceLatest`（仅当其 `ProgId` 明确指向 `WorkBuddy.*` 或 `Doubao*` 时才提示/介入，且 Win11 `UserChoiceLatest` 带系统 Hash 保护）。
   - 清理 `Applications\WorkBuddy.exe` 与 `Applications\Doubao.exe` 时需注意 `NoOpenWith=""` 键值的作用：删掉 `OpenWithProgids` + `RegisteredApplications` + `Capabilities` + ProgIDs 后，保留 `NoOpenWith=""` 反而能阻止 Explorer 将裸 exe 放进“打开方式”。
   - 清理完成后统一调用 `SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, NULL, NULL)` 刷新资源管理器缓存。
3. **待与 GPT 分析结果交叉核对的 `[UNVERIFIED]` 清单**：
   - WorkBuddy 旧版 NSIS 安装包（`installer.exe`）内部是否还残存写注册表或 `.md` 默认键/备份键的逻辑。
   - 豆包非升级普通启动时，6 类文档（`Doubao.Word_` 等）与浏览器（`DoubaoHTM`/`DoubaoPDF`）是否会自愈重写，还是仅 `Doubao.Image` 每次启动重写。
   - 豆包 `disallow_auto_update.flag` 的精确检测路径，以及 `Remote_State` 修改能否在本地持久化压制 `saman_image_viewer_config.enabled`。
   - 豆包 `shellext.dll` 激活时具体的 CLSID GUID。
