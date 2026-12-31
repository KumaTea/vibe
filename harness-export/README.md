# harness-export

多 AI Harness 本地会话历史导出与确定性过滤工具集（纯 Python 标准库，零第三方依赖）。

支持 **WorkBuddy**、**Antigravity**、**Codex (Desktop / CLI)**、**Claude Code Desktop**、**Claude Code CLI**、**Hermes Agent**，统一导出为可读 Markdown，并配套确定性规则过滤脚本 `redact.py`。

---

## For Agents（实现规格）

如需让 AI Agent 根据你本地安装的 Harness 列表与存储格式从零实现同类工具，可直接提供以下需求与约束：

- **只读与零依赖**：纯 Python 标准库（Python 3.14+ 可直接用标准库 `compression.zstd` 读取 Codex 7 天自动压缩的 `.jsonl.zst`）；只读访问各客户端数据库，遇 SQLite 锁自动复制到临时目录读取，绝不修改客户端数据。
- **统一数据模型与无状态增量输出**：
  - 抽象统一的 `Session` / `Event`（user / assistant / thinking / tool / system）模型，各 Harness 独立适配器实现 `collect()`；
  - 支持按工作区过滤（自动兼容 Windows 映射网络盘与 UNC 路径、大小写与 `\\?\` 前缀）、单文件导出、按会话拆分目录（`001.md`..`NNN.md` + `INDEX.md`）、仅列摘要（`--list`）、仅用户消息（`-u`）及完整含思考/工具调用（`--full`）；
  - 输出中不写“导出时间”等动态字段，通过字节/内容比对实现无状态增量写入（未变化跳过写盘以保留 `mtime`）；保留重命名后的现标题与原始自动生成标题；自动去重 Claude Desktop 与 Claude CLI 共享会话；默认跳过子代理会话（WorkBuddy / Antigravity / Codex 等），仅在显式指定 `--subagents`（或按 `--session` 指定 ID）时导出。
- **确定性过滤流水线（`redact.py`）**：
  - 用内置正则（密钥/Token/内网 IP/邮箱/`file:///` 链接）叠加本机不入库的 `redact-rules.local.json` 做原地规则替换为 `[REDACTED]`，**严禁由 LLM 重写对话原文**；
  - 支持 `--chat-export` 模式（剥离 session/工作区元数据、按序号 `--drop` 剔除并重编号）与 `--verify` 复核审计模式。

---

## 对话实录

- **完整演进对话（9 段，跨 4 个 Harness）**：[`chat-export/INDEX.md`](chat-export/INDEX.md)（[`001.md`](chat-export/001.md) – [`009.md`](chat-export/009.md)）

---

## 目录结构

| 文件 | 用途 |
| --- | --- |
| `all.py` | 统一入口：一键导出当前目录或指定工作区的全部 Harness（自动跳过无记录端并去重 Claude Desktop/CLI） |
| `_common.py` | 公共内核：统一数据结构、路径/UNC 归一化、SQLite 只读快照、`.zst`/`.gz` 读取、Markdown 与增量拆分输出 |
| `_claude.py` | Claude Code JSONL 公共解析模块 |
| `wb.py` / `agy.py` / `codex.py` / `cc.py` / `cc_desktop.py` / `hermes.py` | 各 Harness 独立导出器（均可单独运行，CLI 参数一致） |
| `redact.py` | 公开仓库用确定性过滤与 `--verify` 审计脚本（配合本机 `redact-rules.local.json`） |
| `redact-rules.example.json` | 本机私有规则表模板（复制为 `redact-rules.local.json` 使用，默认已被 `.gitignore` 忽略） |

---

## 快速上手

```powershell
# 一键导出当前目录全部 Harness
python all.py                    # 单文件 chat-export.md
python all.py --split            # 拆分为 chat-export/001.md..NNN.md + INDEX.md
python all.py --list             # 仅列出会话摘要
python all.py --only wb,agy      # 仅导出指定 Harness
python all.py -w Z:\work\proj    # 指定工作区（支持映射盘与 UNC）
python all.py -u                 # 仅用户消息（--full 可附带思考与工具调用）
python all.py --subagents        # 同时导出子代理会话（默认跳过）

# 规则过滤与审计（先复制 redact-rules.example.json 为 redact-rules.local.json）
python redact.py --chat-export --drop 2 -i .\chat-export -o .\out\chat-export
python redact.py --verify .\out
```
