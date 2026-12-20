# ai-quota

公开只读的 **AI Harness 实时额度看板**（FastAPI + React/Vite）：在一页内实时展示 **ChatGPT (Codex)**、**Gemini (Antigravity)**、**Claude** 与 **WorkBuddy / CodeBuddy** 的剩余额度与消耗节奏，支持 **「剩余额度」↔「使用速度」** 双视图切换，并内置按需 SWR 缓存与全局防刷硬冷却。

> 演示地址示例：`https://quota.kmtea.eu/`（实际卡片内容与品牌图标仅用于个人额度展示，各品牌名称与 Logo 商标归其各自权利人所有）。

---

## 专供 AI Agent 的实现规格

如果你希望让自己的 AI Agent 结合你正在使用的 AI 工具与订阅组合从零构建一套同类看板，而不必照搬这里的具体代码，可直接把以下规格交给它：

- **定位与展示形态**：
  - 公开只读网页（无需登录），响应式四卡片布局，顶部提供 **「剩余额度」↔「使用速度」** 一键切换。
  - 面向带固定重置周期的订阅（如 5 小时窗口 + 周窗口）：
    - **剩余额度模式**：展示各窗口剩余百分比进度条、重置倒计时与订阅续费日（支持按月自动滚动）。
    - **使用速度（消耗节奏）模式**：对任一窗口计算充裕度 `p = 剩余额度比例 ÷ 剩余时间比例`，进度条宽度封顶 `100%` 不溢出，数值保留真实百分比（如 `134%`），并以语义色区分充裕（≥100%）、稳健（70%–99%）与偏快（<70%）。
  - 面向积分制平台（如月度基础积分 + 多笔不同有效期的奖励积分）：不强行拼凑无意义的总上限条，主数值显示总剩余积分，分项展示月度基础额度与赠送额度；速度模式展示近 7 天日均消耗、预计可用天数与当月基础积分节奏条。
  - 支持静态错误/停用状态卡片（无需外部请求，仅从配置文件读取标题与说明）。
- **缓存与防刷边界（核心约束）**：
  - **无人访问时零轮询**：绝不设后台定时死循环刷上游。
  - **按需 SWR（Stale-While-Revalidate）**：`GET /api/quota` 永远立刻返回当前缓存快照（含 `fetched_at`、`expires_at`、`refreshing`、`stale`），若已过期且无在途任务则后台异步刷新（单飞锁 single-flight）；前端检测到 `refreshing: true` 时短间隔补拉更新。
  - **全局硬冷却与热重启快照**：每个上游独立 TTL（如额度 5–10 分钟、流水 30 分钟），公开接口**不暴露** `force=1` 绕过参数；上游故障时保留旧快照并指数退避（`5m → 15m → 30m`）；成功快照写盘持久化以支持服务热重启。
- **公开安全边界**：
  - 后端对响应字段实行严格白名单，绝不向外暴露邮箱、账号 UID/ID、Token、内网 IP/主机名或原始异常堆栈。
- **实现偏好**：
  - Python 3.11+ FastAPI 托管 API 与构建后的静态前端，React + TypeScript + Vite 前端，提供 `config.example.json` 与 `systemd --user` 部署模板。

---

## 对话与提示词入口

本项目采用多 Agent 协作模式（前台规划与前端实现 + 后端探测、实现与安全审查），完整对话与分阶段提示词如下：

- **主协作对话实录**：[`chat-export/INDEX.md`](chat-export/INDEX.md)（[`001.md`](chat-export/001.md)）
- **分阶段任务提示词（`prompts/`）**：
  - [`prompts/01-backend-probe.md`](prompts/01-backend-probe.md) — 后端接口与上游 CLI 额度结构探测 Prompt
  - [`prompts/02-backend-build.md`](prompts/02-backend-build.md) — 后端 SWR 服务、Provider 适配与单测实现 Prompt
  - [`prompts/03-security-review.md`](prompts/03-security-review.md) — 公开暴露安全性与缓存边界审查 Prompt
- **设计与接口契约文档（`plan/`、`handoff/`）**：
  - [`plan/PLAN.md`](plan/PLAN.md) — 总体实施计划与消耗节奏公式
  - [`plan/probe-report.md`](plan/probe-report.md) — 上游接口实测调研报告
  - [`plan/api-contract.md`](plan/api-contract.md) — 冻结版前后端 JSON API 契约
  - [`handoff/backend-summary.md`](handoff/backend-summary.md) — 后端实现交接摘要

---

## 目录结构

```text
ai-quota/
├── README.md
├── chat-export/              # 主协作对话实录
├── prompts/                  # 后端探测、构建与安全审查提示词
├── plan/                     # 架构计划、探测报告与冻结 API 契约
├── handoff/                  # 后端阶段交接摘要
├── backend/                  # FastAPI 后端、SWR 缓存与 4 个 Provider 适配
├── frontend/                 # React + TypeScript + Vite 前端源码与 SVG 图标
├── tests/                    # pytest 单元测试（35 项）
├── deploy/                   # systemd --user 服务单元与 Linux 部署说明
├── config.example.json       # 配置文件模板
└── pyproject.toml
```

---

## 快速使用（参考源码）

### 1. 准备配置与后端依赖

```bash
cp config.example.json config.json
chmod 600 config.json

# 使用 uv 安装依赖并运行单元测试
uv sync
uv run pytest
```

### 2. 构建前端并启动服务

```bash
cd frontend
npm ci
npm run build
cd ..

uv run python -m backend.main
```

服务默认监听 `0.0.0.0:18765`，同时提供 `/api/quota`、`/api/health` 与静态页面托管。Linux `systemd --user` 常驻部署详见 [`deploy/README.md`](deploy/README.md)。
