# Phase 2 技术规格与实施蓝图：AppAssocGuard（WorkBuddy + 豆包电脑版净化工具）

- **制定日期**：2026-12-19
- **承接人**：Antigravity (Gemini)（新会话直接承接实施）
- **基线取证日期与对象版本**：
  - 取证日期：`2026-12-19`（Windows 11 x64，用户 `[REDACTED]`）
  - **WorkBuddy**：`5.13.2`（Electron `37.10.3-47`，安装目录 `D:\Apps\WorkBuddy`，版本目录 `D:\Apps\WorkBuddy\versions\5.13.2`，用户配置 `[REDACTED]\.workbuddy`）
  - **豆包电脑版（Doubao）**：`2.40.20`（Chromium `147.0.7727.149`，安装目录 `D:\Apps\Doubao`，主程序 `D:\Apps\Doubao\app\Doubao.exe`，用户数据 `[REDACTED]\AppData\Local\Doubao\User Data`）
- **参考归档（同目录内）**：
  - Gemini 独立报告：`gemini/analysis-report.md`
  - GPT 独立报告：`gpt/analysis-report.md`
  - GPT 设计提案：`gpt/design-proposal.md`
  - 三方对比与 `WorkBuddyGuard v2.2.0` 查漏补缺报告：`comparison-report.md`

---

## 一、已锁定用户决策（不可违背的硬约束）

1. **技术栈与部署形态**：
   - **C# / `.NET Framework 4.8` + WinForms** 便携桌面程序（面向 Windows 10+ 最终用户零额外运行时安装，不使用要求用户装 `.NET 8/10` 运行时的分发路径）。
   - 无第三方重型 NuGet 运行时依赖（尽量仅用系统自带 BCL；JSON 序列化优先使用内置轻量封装或 `System.Web.Script.Serialization` / 手写严格 JSON 读写，避免多 DLL 拖家带口，最终目标为单 `.exe` 或极简目录）。
   - 无常驻服务、无后台守护、无提权默认启动（以普通用户权限启动，首屏默认仅执行只读扫描）。
   - 同时支持可选命令行参数（如 `--scan` / `--dry-run` / `--export` 等只读诊断模式，方便测试与自动化核验）。
   - **界面布局与零图标资源约束**：
     - 左侧设置**图标侧边栏**，包含 **3 个固定入口**：**全部**、**WorkBuddy**、**豆包**。点击“全部”进入全局视图（同时展示并可统一修复所有已检测目标）；点击“WorkBuddy”或“豆包”进入对应应用的专属修复选项与状态视图。
     - **程序本身不打包任何图标资源（零内嵌 `.ico`/`.png`）**：
       - 若本机已安装 WorkBuddy / 豆包，侧边栏图标直接从对应已安装软件动态提取（例如 `Icon.ExtractAssociatedIcon` 或 `Shell32.dll!ExtractIconExW` 读取 `WorkBuddy.exe`、`Doubao\app\Doubao.exe` / `Doubao\icon.ico`）；
       - 若某应用未安装，则显示纯文字标签或从 Windows 系统 DLL（`Shell32.dll` / `imageres.dll`，优先通过 `Shell32.dll!SHGetStockIconInfo` 或 `ExtractIconExW`，如禁用/缺失图标 `shell32.dll` 索引 `109` / `SIID_ERROR` / `SIID_WARNING`）动态取系统图标；“全部”入口同样仅从系统 DLL（如 `SHGetStockIconInfo` 的 `SIID_SHIELD` / `SIID_APPLICATION`）动态取图标，所有系统图标提取均带文字兜底，提取失败不崩。
2. **清理深度（采纳 GPT 安全方案）**：
   - **首版严格执行“仅删值（Value-Only）”清理，不做任何注册表子树删除（`DeleteSubKeyTree` 禁用）**。
   - 清理目标严格限定为当前用户 `HKCU` 下已归属验证的广告值：
     - `HKCU\Software\Classes\.<ext>\OpenWithProgids` 中对应的 WorkBuddy / Doubao ProgID 值
     - 对应 `Capabilities\FileAssociations` 下的 `.<ext>` 值
     - WorkBuddy 的 `HKCU\Software\Classes\Applications\WorkBuddy.exe\SupportedTypes` 下的 `.<ext>` 值
   - **绝不触碰的保护红线（硬编码 Denylist，独立于适配器规则）**：
     - 严禁写入/删除/篡改/伪造 `UserChoice`、`UserChoiceLatest`（含子键与 Hash）及 `UrlAssociations`
     - 严禁删除任何共享父键（`.ext`、`OpenWithProgids`、`Applications`、`RegisteredApplications`、`Software\Doubao`、`Software\Classes`）
     - 严禁删除 `Applications\WorkBuddy.exe` 与 `Applications\Doubao.exe` 上的 `NoOpenWith=""`
     - 严禁删除 `DoubaoHTM.<SUFFIX>` 类键或其 `URLAssociations`（浏览器 13 个 URL 协议仍依赖它）
     - 严禁触碰私有协议（`workbuddy`、`buddy-app`、`doubao` + `DoubaoLinkRouter`、`doubaoapp`）、`App Paths\Doubao.exe`、通知 COM/AUMID（`{B8A67BE8-...}`、`{7B0250C3-...}`、`WorkBuddy.WorkBuddy`）、`Uninstall`、`WbXdeskSvc` 服务、`HKCU\Software\DoubaoImeIdentity`、`\PcLauncher-WorkBuddy` 计划任务、`ApplicationAssociationToasts`、`OpenWithList` / `MRUList`。
   - **只读报告项（不自动改动，仅展示状态与风险提示）**：
     - `HKLM` 匹配项（首版 report-only）
     - WorkBuddy `WorkBuddyShareTarget` MSIX 包状态（仅展示，不自动卸载）
     - 豆包 `shellext.dll` / `shellextcore.dll` 休眠或激活状态，以及 9 个标准 Explorer 右键菜单位置（`*\shell`、`*\shellex\ContextMenuHandlers`、`Directory\shell`、`Directory\Background\shell`、`Directory\shellex\ContextMenuHandlers`、`Folder\shell`、`Drive\shell`、`DesktopBackground\Shell`、`AllFilesystemObjects\shell`）扫描结果
     - 历史遗留项（如 `HKCU\Software\Classes\.md` 的 `Markdown_backup` 值或指向目标软件的直接扩展名默认值）
     - 通过 `Shlwapi.dll!AssocQueryStringW` 查询每个扩展名当前真实生效的处理程序；若目标软件已是某扩展名的当前默认处理程序，**阻止对该扩展名执行清理**，并提示用户先通过 `ms-settings:defaultapps` 切换默认应用。
3. **WorkBuddy Marker 策略（采纳 GPT 方案）**：
   - **只读取并保留** `[REDACTED]\.workbuddy\settings.json` 中已存在的 `officeFileAssociationsRepairMarker`（及 `officeFileAssociationsRepairRetry`、`officeMarkdownDefaultClaimAttempted`、`windowsDefaultOpenFallbackClaims`）。
   - **绝不伪造、不锁定、不强写 marker**；在扫描面板解析并展示当前 marker 状态（匹配当前 `activation.record` / `WorkBuddy.exe` mtime / 扩展名集 vs. 失配/缺失告警，提示用户“升级后请先正常启动一次 WorkBuddy 让其写好新版本 marker，退出后再运行本工具清理”）。
4. **备份与回滚机制（采纳 GPT 事务日志方案）**：
   - 任何写入前，必须先将**结构化 JSON 事务日志（Journal）**写入用户确认的私有本地目录并回读校验完整性。
   - Journal 记录内容：Schema 版本、机器名、当前用户 SID、OS 版本、工具/规则版本、操作计划哈希（Plan ID）、每条操作的精确 Hive/RegistryView（`Registry64`/`Registry32`）/SubKey/ValueName（区分默认空名与命名值）/ValueKind（完整覆盖 `String`、`ExpandString`、`Binary`、`DWord`、`QWord`、`MultiString`、`None`）/原始存在状态（存在空串 vs. 键/值缺失）/精确字节前镜像（Preimage Base64 或原值）/预期后镜像（Postimage）/逐条提交状态（`Pending` → `Committed` / `Failed` / `RolledBack`）。
   - **写入前并发漂移校验**：单机互斥锁（Mutex）保护；逐条写入前即时复核 SID、当前生效默认程序、目标值精确旧字节；若发生漂移（被应用或用户改写），立即中止并要求重新扫描。
   - **安全回滚（撤销 / 故障恢复）**：仅回滚 `Committed` 且当前注册表实际状态仍等于预期 `Postimage` 的项；若某项在清理后已被用户或第三方程序重新写入新值，**绝不覆盖新值**，标记为冲突并报告。
   - **Shell 刷新**：批次写入或回滚完成后，调用一次 `Shell32.dll!SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, IntPtr.Zero, IntPtr.Zero)`，不重启 `explorer.exe`。
5. **自动更新策略（默认保留、完全解耦）**：
   - 默认清理流程**完全不碰** WorkBuddy 或豆包的任何更新设置、更新缓存、环境变量或更新服务。
   - 扫描页可只读展示两者的更新状态信息（如 WorkBuddy `app-config.json` `startupForceAutoUpdate` 状态、豆包 `saman_update_info` / `VULCAN_UPDATE_DISALLOW_AUTO_UPDATE` 状态），不提供未经验证的全局禁更新写操作。
6. **运行中进程检测**：
   - 写操作前检测 `WorkBuddy.exe` / `WorkBuddy-app.exe` / `Doubao.exe` 是否正在运行；若正在运行，**阻断写入或弹出强警告**（建议先完全退出对应软件），但**绝不自动强杀进程**。

---

## 二、已合并验证的双软件基线数据（测试与规则黄金夹具）

### 2.1 WorkBuddy (`5.13.2`)
- **安装识别**：`D:\Apps\WorkBuddy\activation.record`（当前版本 `5.13.2`）+ `D:\Apps\WorkBuddy\WorkBuddy.exe` + `versions\<ver>\resources\app.asar`（卸载项显示版本可能滞后如 `5.12.3`，以 `activation.record` 与活跃路径为准）。
- **10 个 ProgID / 37 个扩展名**：
  - `WorkBuddy.doc` (8): `.doc .docm .docx .dot .dotm .dotx .wps .wpt`
  - `WorkBuddy.xls` (7): `.csv .xls .xlsm .xlsx .xlt .xltm .xltx`
  - `WorkBuddy.ppt` (6): `.pot .potm .potx .ppt .pptm .pptx`
  - `WorkBuddy.pdf` (1): `.pdf`
  - `WorkBuddy.md` (1): `.md`
  - `WorkBuddy.html` (3): `.html .mht .mhtml`
  - `WorkBuddy.txt` (1): `.txt`
  - `WorkBuddy.image` (5): `.jpeg .jpg .png .svg .webp`
  - `WorkBuddy.audio` (4): `.aac .m4a .mp3 .wav`
  - `WorkBuddy.xmind` (1): `.xmind`
- **三处广告值**：
  1. `HKCU\Software\Classes\.<ext>\OpenWithProgids` :: `WorkBuddy.<icon>` (`REG_SZ`, `""`)
  2. `HKCU\Software\Classes\WorkBuddy.Capabilities\FileAssociations` :: `.<ext>` (`REG_SZ`, `WorkBuddy.<icon>`)
  3. `HKCU\Software\Classes\Applications\WorkBuddy.exe\SupportedTypes` :: `.<ext>` (`REG_SZ`, `""`)

### 2.2 豆包电脑版 (`2.40.20`)
- **安装识别**：`HKCU\Software\Doubao`（`InstallDir`, `Version`, `DataDir`）+ `D:\Apps\Doubao\Doubao.ini` + `D:\Apps\Doubao\app\Doubao.exe`。浏览器动态后缀从 `HKCU\Software\RegisteredApplications` 中匹配 `Doubao.<26位Base32>` 动态发现，**严禁硬编码本机后缀 `EXAMPLE234567234567234567A`**。
- **三套独立分组（9 个 ProgID / 31 个去重扩展名 / 34 条路由）**：
  - **分组 1：豆包文档与代码（6 类，可按分组勾选）**
    - `Doubao.Word_` (2): `.doc .docx`
    - `Doubao.Excel_` (2): `.xls .xlsx`
    - `Doubao.CSV_` (1): `.csv`
    - `Doubao.PPT_` (1): `.pptx`
    - `Doubao.Markdown_` (1): `.md`
    - `Doubao.Html_` (2): `.htm .html`
    - Capabilities 根：`HKCU\Software\Doubao\AppProtocolHandlers\<ProgID>\Capabilities\FileAssociations`
  - **分组 2：豆包图片查看器（1 类，16 扩展名；注意提示“下次启动若云控开启可能重注册”）**
    - `Doubao.Image` (16): `.apng .avif .avifs .bmp .cur .dib .gif .ico .jfif .jpe .jpeg .jpg .png .rle .web .webp`（保留字面拼写 `.web` 与 `.avifs`）
    - Capabilities 根：`HKCU\Software\Doubao\AppProtocolHandlers\Doubao.Image\Capabilities\FileAssociations`
  - **分组 3：豆包浏览器文件关联（默认不预勾选或独立分组展示，保留 URL 协议）**
    - `DoubaoHTM.<SUFFIX>` (8): `.htm .html .mhtml .shtml .svg .webp .xht .xhtml`
    - `DoubaoPDF.<SUFFIX>` (1): `.pdf`
    - Capabilities 根：`HKCU\Software\Clients\StartMenuInternet\Doubao.<SUFFIX>\Capabilities\FileAssociations`
  - **双重路由提醒**：`.htm`、`.html`、`.webp` 在豆包中同时挂了两条路由（文档/图片 + 浏览器），UI 规划器需清晰标注残余路由，避免用户只删一条后疑惑为何打开方式里还有豆包。

---

## 三、建议代码结构（面向可测试性与可扩展性）

建议将项目建在 `[REDACTED]`（或独立仓库目录），采用 **Core 抽象层 + App 适配器 + WinForms UI** 分层，所有注册表/文件系统/进程/Shell 交互通过接口抽象，确保无须动真机注册表即可跑完 100% 单元测试与故障注入测试：

```text
AppAssocGuard.sln
├── src/
│   ├── AppAssocGuard.Core/              # .NET Framework 4.8 类库（可被单测直接引用）
│   │   ├── Abstractions/                # IRegistryStore, IFileSystem, IProcessChecker, IAssociationQuery, IShellNotifier
│   │   ├── Models/                      # RegistryValueSnapshot, AssociationEdge, CleanupPlan, JournalEntry, JournalDocument
│   │   ├── Discovery/                   # AssociationGraphBuilder, ShellContextMenuScanner, OwnershipValidator
│   │   ├── Rules/                       # ProtectedPathDenylist, ProductAdapter 接口, WorkBuddyAdapter, DoubaoAdapter
│   │   ├── Planning/                    # CleanupPlanner（生成确定性 PlanId、去重、检测当前默认冲突、展示残余路由）
│   │   ├── Journal/                     # JsonJournalStore（原子写入+回读校验、结构化 JSON 序列化、单机 Mutex）
│   │   ├── Execution/                   # TransactionalExecutor（写前漂移校验、逐条提交、故障自动安全回滚、显式撤销）
│   │   └── Native/                      # Win32RegistryStore（显式区分 Registry64/Registry32）、ShlwapiAssocQuery、Shell32Notify
│   └── AppAssocGuard.App/               # .NET Framework 4.8 WinForms 可执行程序（GUI + 只读 CLI 入口）
│       ├── MainForm.cs                  # 首屏只读扫描、按产品/分组勾选、精确变更预览、日志导出、一键回滚入口
│       └── Program.cs                   # 支持无参 GUI 与 --scan / --dry-run / --export-report 只读 CLI
└── tests/
    └── AppAssocGuard.Tests/             # 单元测试（内存 FakeRegistryStore + R1/R2 黄金夹具 + 漂移/中断/权限拒绝故障注入）
```

> **开发与分发细节**：
> - `AppAssocGuard.Core` 与 `AppAssocGuard.App` 可在最终发布时合并编译为**单 `.exe`**（或单项目含 `Core/` 目录 + `Tests/` 通过项目引用直接测），确保分发给普通 Win10+ 用户时只需拷贝**一个几百 KB 的 `AppAssocGuard.exe`**！

---

## 四、远程 Windows 10 测试与编译环境（`[REDACTED]` / `[REDACTED]`，已实测连通）

用户倾向于在隔离的 Windows 10 测试机 **`[REDACTED]`** 上安装 `.NET SDK` 并编译/测试，不在主力机安装 SDK。以下为 `2026-12-20` 实测核验结果：

- **SSH 连接方式**：
  ```powershell
  ssh -o BatchMode=yes -i '[REDACTED]' [REDACTED] '<cmd命令>'
  ```
  - 默认登录 Shell：`cmd.exe`；支持 `scp`（远端路径 `C:\Pkgs\OpenSSH\scp.exe`）、`tar.exe`、`curl.exe`、`powershell.exe`（Windows PowerShell 5.1；通过 `-EncodedCommand` 调用时记得首行加 `$ProgressPreference = 'SilentlyContinue'` 以免输出 CLIXML 进度块）。
- **系统与硬件画像（精简版 Windows 10）**：
  - OS：`Microsoft Windows 10 专业版 (10.0.19045.6691)` x64（非常适合同步验证 Windows 10 兼容性！）
  - 资源：28 核 / 8 GB RAM；`C:` 剩余 `18.99 GB`，**`D:` 剩余 `28.64 GB`**，`E:` 剩余 `3.85 GB`
  - 权限：`IsAdmin = True`（`[REDACTED]\[REDACTED]` 具有管理员权限）
  - 内置 `.NET Framework 4.8`：**已安装**（`Version = 4.8.04084`, `Release = 528372 >= 528040`）+ `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`
  - 缺失项（精简版特性）：无 `dotnet`、无 `pwsh`、无 `winget`、无 `choco`、无 `scoop`、无 `git`
  - 网络连通性（已实测 **HTTP 200 OK**）：`https://dot.net/v1/dotnet-install.ps1`、`https://api.nuget.org/v3/index.json`

### 在 `[REDACTED]` 上安装便携版 `.NET 8 SDK` 并编译 `net48`（零 MSI / 零 winget / 零 VS）
因为精简系统无 `winget` 且不适合依赖复杂 MSI/AppX，直接用微软官方便携解压脚本装到 `D:\dotnet` 最稳妥：
```powershell
# 在 [REDACTED] 上执行（PowerShell 5.1）：
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
New-Item -ItemType Directory -Force -Path 'D:\dotnet' | Out-Null
Invoke-WebRequest 'https://dot.net/v1/dotnet-install.ps1' -OutFile 'D:\dotnet\dotnet-install.ps1' -UseBasicParsing
& 'D:\dotnet\dotnet-install.ps1' -Channel 8.0 -InstallDir 'D:\dotnet' -NoPath
& 'D:\dotnet\dotnet.exe' --list-sdks
```
- 在项目 `.csproj` 中设置 `<TargetFramework>net48</TargetFramework>` 并引用纯编译期参考程序集包：
  ```xml
  <PackageReference Include="Microsoft.NETFramework.ReferenceAssemblies.net48" Version="1.0.3" PrivateAssets="all" />
  ```
- 编译与回传流程：本机将 `src/` 与 `tests/` 用 `tar` 或 `scp` 同步到 `[REDACTED]` 的 `D:\build\AppAssocGuard\` → 远端执行 `D:\dotnet\dotnet.exe test` 与 `D:\dotnet\dotnet.exe build -c Release` → `scp` 拉回生成的单文件 `.exe` 到本机验证（同时可在 `[REDACTED]` 这台 Win10 上直接跑 `--scan` 与 Win10 兼容性验证！）。

---

## 五、Phase 2 验收门禁（新会话编写与测试标准）

1. **只读扫描零写入**：`--scan` / 首屏启动不创建或修改任何注册表键、文件或触发 `SHChangeNotify`。
2. **黄金夹具覆盖**：单元测试使用本机 R1/R2 实测结构（WorkBuddy 37 项 + 豆包 34 项 / 31 扩展名 + 双重路由 `.htm/.html/.webp` + 全部保护锚点）验证识别与规划 100% 准确。
3. **保护红线不可突破**：测试验证 Denylist 硬拦截 `UserChoice`、`UserChoiceLatest`、`NoOpenWith`、私有协议、`DoubaoHTM.*` URL 依赖、`DoubaoImeIdentity` 等，且默认不触碰任何更新设置。
4. **事务回滚故障注入**：模拟权限拒绝、写入中途崩溃、清理后被第三方修改再执行回滚（验证绝不覆盖第三方新值）、非法/损坏 Journal 拒绝执行。
5. **本机只读实测**：在本机运行编译后的 `--scan` / GUI 预览，核对扫描输出与 `comparison-report.md` 71 条路由完全一致，由用户亲自确认后再决定是否点击执行写入。
