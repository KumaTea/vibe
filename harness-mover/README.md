# harness-mover

Windows AI Agent Harness 项目与会话干净迁移工具（纯 Python 标准库，零外部依赖）。

支持 **Codex (Desktop + CLI)**、**Antigravity**、**WorkBuddy**。

> **只动数据库，不动源码文件**：仅重绑各 Harness 内部的 SQLite 数据库、Protobuf 摘要缓存、JSON 配置与压缩 rollout 会话记录，不移动或删除磁盘代码目录。

---

## For Agents（实现规格）

如需让 AI Agent 为你的环境或新增 Harness 复刻同类迁移工具，可直接提供以下需求与约束：

- **职责边界**：仅修改各 Harness 本地元数据与会话索引，不触碰项目源码；执行前校验目标目录存在；默认 `--dry-run` 预览，显式 `--apply` 才写入。
- **两种模式**：
  - `merge`：整项融合（源项目全部主/子会话统一 `cwd` 至目标根目录，清理源项目注册表与侧边栏残留，可选 `--create-target` 自动新建目标项目）；
  - `pick`：交互式或 `--sessions` 前缀多选部分会话迁入目标项目，自动级联子 Agent 会话，源项目保持不动。
- **安全与回滚机制**：
  - 写入前通过 Win32 API 精确检测目标 Harness 活跃进程（排除常驻沙箱服务与浏览器 Native Host），运行中则自动轮询等待用户退出并落盘 WAL 后再写入；
  - 写入前自动备份全部涉及的 `.sqlite`（含 `-wal`/`-shm`）、`.db`、`.pb`、`.json`、`.jsonl(.zst)` 至 `~/.harness-mover-backups/<timestamp>/`，支持 `rollback` 一键无损还原。
- **各端关键细节**：
  - **Codex**：同步双轨 Project ID（legacy UUID + App-Server UUIDv7）、`state_*.sqlite` 扩展路径 `\\?\` 与 `sandbox_policy`、`codex.db`、`config.toml` 与 `.jsonl.zst`（Python 3.14+ 标准库 `compression.zstd`）；
  - **Antigravity**：按 Protobuf wire format 无损改写 `trajectory_metadata_blob`、`conversation_summaries.db`（含 `conversations_fts`）与 `agyhub_summaries_proto.pb`，并克隆目标项目 Workspace 子消息、清理 `app_storage.json`；
  - **WorkBuddy**：同步 `workbuddy.db`（注意 `sessions.cwd` 正斜杠 vs `spaces`/`workspaces` 反斜杠）、移动 `projects/<slug>/` 下会话文件、软删除源空间并清侧边栏缓存。

---

## 对话实录

- **完整调研、设计与验证对话**：[`chat-export/INDEX.md`](chat-export/INDEX.md)（[`001.md`](chat-export/001.md)）

---

## 目录结构

| 文件 | 用途 |
| --- | --- |
| `move.py` | CLI 入口（`list` / `merge` / `pick` / `rollback`） |
| `_common.py` | 路径归一化、Win32 进程检测与退出等待、交互式多选、快照备份与回滚 |
| `_proto.py` | 纯 Python 无损 Protobuf wire-format 解析/编码器 |
| `codex.py` / `agy.py` / `wb.py` | Codex / Antigravity / WorkBuddy 迁移适配器 |
| `tests/test_migration.py` | 单元测试与隔离副本端到端迁移/回滚验证 |

---

## 快速上手

需要 Python 3.10+（推荐 Python 3.14+ 以原生支持 `.jsonl.zst`）。

```powershell
# 1. 查看三端已注册项目及运行状态
python move.py list

# 2. 查看某项目下的全部会话（按创建时间升序）
python move.py list --src C:\work\my-app

# 3. 整项融合预览（默认 Dry-Run）
python move.py merge --src C:\work\my-app --dst D:\repo\mono

# 4. 确认无误后执行（客户端运行中会自动等待退出；目标未注册可加 --create-target）
python move.py merge --src C:\work\my-app --dst D:\repo\mono --apply

# 5. 部分会话交互式或前缀挑选迁移
python move.py pick --src C:\work\misc --dst D:\repo\mono
python move.py pick --src C:\work\misc --dst D:\repo\mono --sessions a1b2c3d4 --apply

# 6. 查看或回滚最近一次备份快照
python move.py rollback --list
python move.py rollback
```
