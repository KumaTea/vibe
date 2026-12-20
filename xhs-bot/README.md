# xhs-bot

小红书私信转发至 Telegram 机器人（Vibe Coding 实战项目）：主号在小红书 App 内直接私信转发笔记/评论给专用小号，运行在 Linux 容器内的有头 Chrome 通过**纯被动 CDP + WebSocket 帧解码（0 刷新）**实时截获消息，落盘至 SQLite，再经原生 Telegram Bot HTTP API 转发至目标群聊。

本项目以**完整的 AI 协作提示词与对话演进实录（[`chat-export`](chat-export/INDEX.md)）**为核心开源内容，辅以完整的 Python 守护进程源代码与调研设计文档，方便直接参考或交由你自己的 AI Agent 按需从零实现。

---

## 专供 AI Agent 的实现规格

如果你希望让自己的 AI Agent 按需从零编写，而不必照搬本仓库的既有代码，只需把以下需求交给它：

- **目标**：监听小红书网页端私信（主号把小红书笔记或评论私信转发给专用小号），实时将内容转发到指定的 Telegram 群聊/频道，并用 SQLite 去重持久化。
- **采集方式（核心约束）**：连接已登录 `https://www.xiaohongshu.com/chat` 的本机官方 Chrome CDP 端口（仅启用 `Network` + `Page` 域，**禁止** `Runtime.enable` 或向页面注入脚本，禁止频繁刷新页面）。通过被动解码推流 WebSocket（`apppush-rws.xiaohongshu.com/rwp`）的 `biz="im"` Base64 + Protobuf 内嵌 JSON 帧实现零刷新实时截获，并在 WS 断线或接口 HTTP 500 时节流刷新自愈。
- **消息形态与投递规则**：
  - 仅处理白名单发送者（主号）的消息，忽略系统通知。
  - **笔记卡片 / 评论转发**：采用**发后精简（Send-then-Edit）**——先发送 `<前缀> <完整链接>`（关闭网页预览）以触发群内解析 Bot，延迟约 1 秒后自动编辑为简洁的 HTML 标题链接（评论转发同时保留 `<blockquote>` 评论引用）。
  - **附言重排**：短时间窗口内（约 1.5–2 秒）对同批次到达的卡片与附言做聚类，确保笔记卡片始终排在附言之前发送。
  - **并发安全**：防抖调度任务与在途 Telegram HTTP 发送任务必须分离，避免新事件取消正在等待回执的发送协程导致重复推送。
- **异常告警**：连续接口异常时熔断，并向告警会话发送带冷却期的通知（可附远程桌面/noVNC 扫码入口）。
- **实现偏好**：Python 3.11+，极简依赖（仅需 `websockets` + 标准库 `sqlite3`/`urllib`），支持 `DRY_RUN` 与环境变量配置。

---

## 对话与提示词入口

完整的 AI 编程对话实录位于 **[`chat-export/INDEX.md`](chat-export/INDEX.md)**，按时间顺序记录了从零搭建环境到上线排障的 5 个完整阶段：

1. **[会话 1：`chat-export/001.md`](chat-export/001.md)** — PVE Debian 13 + Intel DG1 硬件加速容器搭建、Headless Wayland (`labwc` + `wayvnc` + `noVNC`)、锁版本官方 Chrome、小红书 Web IM 抓包、`wss://apppush-rws.xiaohongshu.com/rwp` 零刷新直解析与附言聚类重排。
2. **[会话 2：`chat-export/002.md`](chat-export/002.md)** — 架构原理解析、HTTP 500 立即刷新与 WebSocket 断线自愈、守护进程模块化重构、独立标签页防劫持、异常告警通道与通用远程浏览器容器抽象。
3. **[会话 3：`chat-export/003.md`](chat-export/003.md)** — Telegram Bot API Rich Message / HTML 格式实验，以及兼顾解析 Bot 触发与群聊美观的“发后精简（Send-then-Edit）”机制落地。
4. **[会话 4：`chat-export/004.md`](chat-export/004.md)** — 多 Agent 协作编排：面向排查 Telegram 重复发送问题编译结构化任务 Prompt（附上下文、边界与验收标准）。
5. **[会话 5：`chat-export/005.md`](chat-export/005.md)** — Codex 执行线上日志与 SQLite 取证、定位并复现 `schedule_flush` 并发取消竞态 Bug、补齐回归测试并完成修复。

> 延伸背景文档（AI 协作前期输入与选型依据）：
> - [初版可行性调研](docs/workbuddy-initial-research.md)
> - [补充验证与 Redroid 评估](docs/research.md)
> - [架构设计讨论稿](docs/architecture-discussion.md)
> - [分阶段实施计划书](docs/plan.md)

---

## 核心特性（源代码实现）

- **纯被动零刷新截获**：仅连接已有 Chrome 的 CDP（`Network` + `Page` 域），绝不调用 `Runtime.enable` 或注入页面脚本；直接解码 `apppush-rws.xiaohongshu.com/rwp` 的 `biz="im"` Base64 + Protobuf 内嵌 JSON 帧，毫秒级触发转发。
- **多形态消息处理**：
  - **普通笔记（`content_type=3`）**：采用**发后精简（Send-then-Edit）**——首条发送 `<前缀> <完整URL>`（关闭链接预览）触发解析 Bot（如 `@ParseHubot`），延迟 `EDIT_DELAY_SEC`（默认 1.0 秒）后自动编辑为纯可点击标题链接 `<a href="...">标题</a>`。
  - **帖子评论转发（`type=shareComment`）**：同上发后精简，并保留 Telegram 原生 `<blockquote>评论内容</blockquote>`。
  - **转发笔记附带留言**：内置缓冲与聚类窗口（默认 `FLUSH_DELAY_SEC=1.5s`、`CLUSTER_WINDOW_MS=2000ms`），自动将同毫秒发出的笔记卡片排在附言之前发送。
  - **普通非笔记文本**：由 `FORWARD_NON_NOTE` 控制原样转发或丢弃（系统通知 `content_type=0` 始终忽略）。
- **异常自愈与熔断告警**：
  - 首次捕获 `unread_count` / `user/me` / `messages/history` HTTP 500 或接口异常时立即节流刷新自愈；连续 2 次异常则熔断并向 `TG_ALERT_CHAT_ID` 发送带 noVNC 地址的扫码恢复告警。
  - 监听推流 WebSocket 断线与非预期重连，防抖刷新补齐断线空窗期漏推消息。
  - 仅绑定 `xiaohongshu.com` 标签页，不劫持其他标签页；小红书标签页被误关时自动通过 CDP 新建专用标签页。
- **轻量持久化与可靠投递**：
  - 仅依赖 `websockets` 与 Python 标准库（`sqlite3`、`urllib`），WAL 模式落盘完整卡片元数据与 `msg_id` 去重。
  - 分离防抖等待任务与在途发送任务，避免并发触发取消在途 HTTP 请求导致重复发送。

---

## 目录结构

```text
xhs-bot/
├── README.md                          # 中文说明与提示词入口（本文件）
├── chat-export/                       # 【核心】完整 AI 对话与提示词记录
│   ├── INDEX.md                       # 提示词总索引
│   ├── 001.md                         # 容器搭建、抓包与零刷新 WS 接收
│   ├── 002.md                         # 断线自愈、模块化重构与通用浏览器容器化
│   ├── 003.md                         # 发后精简（Send-then-Edit）格式演进
│   ├── 004.md                         # 多 Agent 协作排障 Prompt 编译
│   └── 005.md                         # 并发调度竞态定位与回归测试修复
├── docs/                              # 前期调研、架构讨论与分阶段实施计划
│   ├── workbuddy-initial-research.md
│   ├── research.md
│   ├── architecture-discussion.md
│   └── plan.md
└── daemon/                            # Python 中继守护进程源代码与单测
    ├── pyproject.toml
    ├── .env.example                   # 环境变量配置模板
    ├── xhs_relay/
    │   ├── __init__.py
    │   ├── __main__.py                # `python -m xhs_relay` 入口
    │   ├── cdp.py                     # CDP 目标发现与独立标签页创建
    │   ├── config.py                  # 环境变量配置加载
    │   ├── daemon.py                  # 主事件循环、WS/XHR 监听与调度
    │   ├── models.py                  # 消息与待发队列数据模型
    │   ├── parser.py                  # 双层 JSON / Protobuf WS 帧解析与重排
    │   ├── store.py                   # SQLite WAL 持久化与去重
    │   └── telegram.py                # 原生 HTTP Telegram 客户端与告警冷却
    └── tests/
        └── test_xhs_relay.py          # 单元测试（10 项）
```

---

## 快速使用（源代码）

### 1. 前置条件
- Python `>= 3.11`（推荐使用 [`uv`](https://docs.astral.sh/uv/)）
- 一个已通过官方 Chrome 启动并开启本机 CDP 端口的浏览器实例（注意：Chrome 136+ 需指定非默认 `--user-data-dir` 才允许 `--remote-debugging-port`，且**不要**传入 `--enable-automation`）：

```bash
google-chrome-stable \
  --user-data-dir=/path/to/chrome-profile \
  --remote-debugging-address=127.0.0.1 \
  --remote-debugging-port=9222 \
  --disable-background-timer-throttling \
  --disable-backgrounding-occluded-windows \
  --disable-renderer-backgrounding
```

- 在该浏览器中打开 `https://www.xiaohongshu.com/chat` 并使用专用小号扫码登录，同时主号与小号互关。

### 2. 配置环境变量

复制 [`daemon/.env.example`](daemon/.env.example) 并填入实际值（必填项为 `ALLOWED_SENDER_ID`、`TG_BOT_TOKEN`、`TG_CHAT_ID`）。

### 3. 运行守护进程与单元测试

```bash
cd daemon

# 运行全部单元测试
uv run python -m unittest discover -s tests -v

# 加载环境变量后启动守护进程（建议先设 DRY_RUN=true 试跑验证）
uv run python -m xhs_relay
```

---

## 免责说明

- 本项目仅供个人学习、工作流自动化与 AI 辅助编程实践参考，使用前请遵守相关平台服务条款与法律法规。
