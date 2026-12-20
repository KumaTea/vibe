# Harness Cleaner

面向 **WorkBuddy** 与 **豆包电脑版（Doubao）** 的 Windows 文件关联安全净化与可选更新控制工具（C# / `.NET Framework 4.8` WinForms + 只读诊断 CLI，单文件便携形态；解决方案与内部命名空间沿用初版代号 `AppAssocGuard`）。

> 预编译便携版 `HarnessCleaner.exe` 不直接入库，请从仓库 **Releases** 下载或按下方说明自行编译。

---

## 专供 AI Agent 的实现规格

如果你电脑上遇到其他强占大量文件扩展名（`OpenWithProgids` / `Capabilities\FileAssociations` / `SupportedTypes`）的桌面软件，不必强行改写本仓库的适配器，只需把以下安全方法论与规格交给你的 AI Agent，让它针对你的目标软件现写或扩展即可：

- **两阶段工程法**：
  1. **只读注册表取证（Phase 1）**：先只读扫描目标软件在 `HKCU` / `HKLM` 写入的全部 ProgID、扩展名广告值、`Capabilities`、动态安装后缀、右键菜单扩展与更新配置，区分哪些属于“多余的文件关联广告”、哪些属于“不能动的协议/默认应用/运行依赖”，固化为规格文档与保护红线。
  2. **最小侵入实现（Phase 2）**：基于冻结规格编码与故障注入测试，绝不盲目批量删注册表子树。
- **核心安全红线（硬编码 Denylist，独立于具体软件适配器）**：
  - **仅删值（Value-Only）**：严禁调用 `DeleteSubKeyTree` 删除任何注册表键，只删除经归属校验确认的广告值（`OpenWithProgids`、`Capabilities\FileAssociations`、`Applications\...\SupportedTypes`）。
  - **绝不篡改系统默认**：严禁触碰 `UserChoice` / `UserChoiceLatest` / `UrlAssociations`、共享父键、`NoOpenWith`、私有 URL 协议、浏览器类键、通知 COM/AUMID、`Uninstall`、系统服务、输入法标识、`OpenWithList`/`MRUList`、`RegisteredApplications`、`HKLM`（首版只读报告）。
  - **显式默认 vs 无其他应用兜底默认**：通过 `Shlwapi.dll!AssocQueryStringW` 判断当前生效默认处理器——用户显式绑定的默认扩展名严格阻断；仅因本机无其他软件处理而被唯一 `OpenWithProgids` 兜底的扩展名可标注提示并允许清理。
- **可回滚事务与零侵入体验**：
  - 写前强制原子写入带 `SHA-256` 完整性校验的 JSON 事务日志（原始字节无损保存 `REG_NONE` / `REG_SZ` / `REG_EXPAND_SZ`），配合单机 `Mutex`、写前并发漂移校验与目标进程运行检测（不强杀进程）；中途出错自动回滚，手动回滚绝不覆盖用户/第三方事后新写的值。
  - **自动更新控制完全解耦**：放在独立标签页，默认不触碰任何更新开关，仅在用户主动切换时修改对应配置并保留 `.bak` 备份。
  - **界面与分发偏好**：WinForms `.NET Framework 4.8`（Windows 10/11 零运行时安装，支持 200% 高 DPI 缩放），普通用户权限启动首屏只读扫描；已安装软件侧边栏图标运行时从目标 `.exe` 动态提取；提供 `--scan --dry-run --export-report` 只读 CLI 模式。

---

## 对话与调研文档入口

本项目完整保留了“双模型（Antigravity + Codex）独立只读取证 → 对比定稿规格 → 编码与实机迭代”的全部对话与设计文档：

- **完整 AI 协作对话实录**：[`chat-export/INDEX.md`](chat-export/INDEX.md)
  1. [`chat-export/001.md`](chat-export/001.md) — Phase 1（Antigravity）：软件行为分析、注册表只读取证与方案评估
  2. [`chat-export/002.md`](chat-export/002.md) — Phase 1（Codex）：WorkBuddy & 豆包文件关联独立取证与 Value-Only 安全架构设计
  3. [`chat-export/003.md`](chat-export/003.md) — Phase 2（Antigravity）：`.NET 4.8` WinForms + 事务引擎编码、52 项单测与 v1.1.0 高 DPI / 更新控制迭代
- **Phase 1 审计与 Phase 2 规格归档（`docs/phase1-audit/`）**：
  - [`docs/phase1-audit/PHASE2-SPEC.md`](docs/phase1-audit/PHASE2-SPEC.md) — 冻结版 Phase 2 技术规格与保护红线
  - [`docs/phase1-audit/comparison-report.md`](docs/phase1-audit/comparison-report.md) — 多方调研对比与查漏补缺报告
  - [`docs/phase1-audit/gemini/analysis-report.md`](docs/phase1-audit/gemini/analysis-report.md) — Gemini 独立注册表与机制取证报告
  - [`docs/phase1-audit/gpt/analysis-report.md`](docs/phase1-audit/gpt/analysis-report.md) — GPT 独立注册表取证报告
  - [`docs/phase1-audit/gpt/design-proposal.md`](docs/phase1-audit/gpt/design-proposal.md) — GPT Value-Only 事务架构与防呆设计提案

---

## 目录结构

```text
HarnessCleaner/
├── README.md
├── AppAssocGuard.sln                 # .NET 解决方案
├── chat-export/                      # Phase 1 + Phase 2 完整 3 段协作对话实录
├── docs/phase1-audit/                # 独立取证报告、对比报告与 Phase 2 规格书
├── src/AppAssocGuard/                # .NET Framework 4.8 WinForms 与核心引擎源码
│   ├── Assets/broom.ico              # 程序主图标资源（6.4 KB）
│   ├── Core/                         # 只读发现、保护红线、适配器、事务执行、JSON 日志与更新控制
│   ├── UI/                           # 200% DPI 适配 WinForms 界面与双缓冲 ListView
│   ├── Strings.cs                    # 集中化中文 UI/CLI 文案
│   ├── CliRunner.cs                  # 只读 CLI 诊断与报告导出
│   └── Program.cs
└── tests/AppAssocGuard.Tests/        # xUnit 单元测试与故障注入套件（52 项）
```

---

## 本地编译与测试（参考源码）

需要 Windows 环境下的 `.NET SDK`（如 `.NET 8 SDK` 配合 `Microsoft.NETFramework.ReferenceAssemblies.net48`）：

```powershell
# 运行全部 52 项单元测试与故障注入测试，并构建 Release 单文件产物
dotnet test AppAssocGuard.sln -c Release

# 产物路径：
# src\AppAssocGuard\bin\Release\net48\HarnessCleaner.exe

# 只读诊断与 Dry-Run 预览（零注册表写入）
.\src\AppAssocGuard\bin\Release\net48\HarnessCleaner.exe --scan --dry-run
```
