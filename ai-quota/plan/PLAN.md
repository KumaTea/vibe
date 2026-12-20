# AI Harness 额度看板（ai-quota）实施计划

## 1. 目标与核心规格

构建一个轻量、公网只读的 **AI Harness 额度看板网页**，通过 Cloudflare Tunnel 对外托管（例如 `quota.kmtea.eu`），实时展示 4 个 AI Harness 卡片，并支持在 **「剩余额度」** 与 **「使用速度（消耗节奏）」** 两种视图间一键切换。

### 1.1 四张卡片规格
| 卡片 | 数据来源 | 剩余额度模式 | 使用速度模式 |
|---|---|---|---|
| **ChatGPT (Codex)** | `[REDACTED]` 上的 `codex` CLI (`codex app-server` rate limits) | 5h 剩余进度条 + 重置时间；周剩余进度条 + 重置时间；订阅计划与续费日期 | `剩余额度% ÷ 剩余重置时间%`（进度条封顶 `100%` 不溢出，数值标注真实比例/充裕度） |
| **Gemini (Antigravity)** | `[REDACTED]` 上的 `agy` CLI（Phase 0 调研确认具体接口与配额维度） | 5h 剩余进度条 + 重置时间；周剩余进度条 + 重置时间（若上游按模型池划分，Phase 1 冻结映射规则）；订阅续费日期 | 同上：`剩余额度% ÷ 剩余重置时间%`，进度条封顶 `100%` 不溢出 |
| **Claude** | 静态配置（`config.json`） | 固定展示账号错误/封号状态卡片（无额度进度条） | 保持封号错误态 |
| **WorkBuddy / CodeBuddy** | `[REDACTED]` 上的 CodeBuddy CLI 凭证调用 `workbuddy.cn/billing/meter/*` | **不显示无意义的内置总上限条**；主数值展示总剩余积分，分项展示月度基础积分（500）与平台奖励/赠送积分（标注每日领取、多笔有效期各异，若接口可查则提示近期到期批次） | 近 7 天日均消耗（`credits/天`）+ 预计可用天数 + 月度 500 基础积分当月节奏进度条（封顶 `100%`） |

### 1.2 「使用速度」模式计算公式（前后端共享口径）
对于任意固定周期窗口（长度 $T$，当前剩余时间 $t_{\text{rem}} = \max(0, t_{\text{reset}} - t_{\text{now}})$，当前剩余额度比例 $q_{\text{rem}} \in [0, 1]$）：
- 剩余时间比例：$\tau_{\text{rem}} = t_{\text{rem}} / T$
- 速度/充裕度比例：
  - 若 $t_{\text{rem}} = 0$（即将重置）：标记 `resetting`，进度条 `100%`
  - 否则：$p = q_{\text{rem}} / \tau_{\text{rem}}$
- 进度条填充宽度：$\min(100\%, p \times 100\%)$（超过 100% 即按当前平均速率到重置时不会用完，进度条显示满格且**不溢出**）
- 数值展示：保留真实百分比（如 `134%` 或 `1.34x`，极端大值如 `>999%` 可封顶显示 `999%+`），并用语义色区分（≥100% 充裕 / 70%–99% 稳健 / <70% 偏快）。
- WorkBuddy：
  - 月度 500 基础积分按当月自然日剩余比例套用同公式计算当月节奏条；
  - 总积分消耗速度 = 近 7 天实际消耗积分 ÷ 7（`credits/day`），预计可用天数 = `total_remaining_credits / credits_per_day`（若近 7 天消耗为 0，展示 `暂无消耗`）。

### 1.3 缓存、SWR（先展示后更新）与自身速率限制策略
为兼顾**秒开体验**、**5 小时窗口新鲜度**与**公网暴露下零上游风控/防刷风险**，采用 **按需触发 + Stale-While-Revalidate (SWR) + 全局硬冷却 + 本地快照持久化**：

| 数据维度 | 推荐缓存过期时间 (TTL) | 理由 |
|---|---|---|
| **ChatGPT / Gemini 实时额度、WorkBuddy 积分余额** | **5 分钟（300s）**（可在 `config.json` 调为 15 分钟 / 900s） | 5 分钟占 5h 窗口约 1.7%，体感新鲜；即使全天持续被访问也最多 12 次/小时，无人访问时 0 次/小时 |
| **WorkBuddy 近 7 天消费流水（计算日均消耗）** | **30 分钟（1800s）** | 涉及分页拉取，且 7 天滑动均值变化极慢，长缓存更轻量 |
| **Claude 状态** | 静态配置（无外部请求） | 零开销 |

**核心刷新与限流机制**：
1. **访问先返缓存（SWR）**：请求 `GET /api/quota` 时**立即返回现有缓存快照**（含 `fetched_at`、`is_expired`、`refreshing`），绝不让页面白屏等待上游 CLI/API。若缓存已过 TTL 且当前无进行中的刷新任务，后端异步触发后台更新；前端检测到 `refreshing: true` 时在 2–3 秒后自动补拉一次（最多 3 次）无缝更新界面。
2. **冷启动持久化**：将最近一次成功快照落盘到 gitignored 本地缓存文件（如 `data/cache.json`，同样严格脱敏），服务重启后也能立即展示最近缓存并后台刷新。
3. **全局硬速率限制（防刷/防爬虫）**：
   - 每个 provider 独立 `asyncio.Lock`（single-flight）+ 全局最小抓取间隔硬下限（即 `ttl`，5 分钟内同一上游最多抓取 1 次）；
   - 公开 `/api/quota` **不提供**绕过冷却的 `force=1` 参数；
   - 上游失败时保留旧快照（标记 `stale: true` 与上次更新时间），并按指数退避冷却（`5m → 15m → 30m`）避免故障期间反复打爆上游接口。

### 1.4 安全、脱敏与可开源规范
- **公开只读访问**：无登录密码，但后端输出必须严格脱敏——**禁止返回**邮箱、账号 ID/UID、Token、内网 IP、内部主机名、私密域名、原始异常堆栈。
- **配置解耦**：仓库仅保留 `config.example.json`；个人 `config.json`（订阅续费日期兜底、Claude 封号文案、监听端口、缓存 TTL）加入 `.gitignore`。
- **凭证驻留**：所有 CLI 登录态仅留在 `[REDACTED]` 本机读取，不跨机复制凭证，也不依赖随时可能休眠的 Windows PC（`pc-launcher` 仅作参考，不作运行时依赖）。
- **Git 规范**：按可公开开源仓库标准组织，Agent 不代执行 `git commit` / `git push`。

---

## 2. 基础设施与部署拓扑（已核实）

1. **运行节点：`[REDACTED]` (`[REDACTED]`)** — 24/7 在线 Linux LXC
   - 已安装并登录：`/home/[REDACTED]/.local/bin/codex` (`0.174.0`)、`/home/[REDACTED]/.local/bin/agy` (`1.5.9`)、`/home/[REDACTED]/.local/bin/codebuddy`。
   - 运行时已就绪：`uv` (`~/.local/bin/uv`)、`python3`、`node` (`/usr/local/bin/node`)。
   - 服务形态：单一轻量 Python Web 服务（FastAPI/Starlette 或标准库 + `uv`）监听 `0.0.0.0:18765`（端口可配置），同时提供 `/api/quota`、`/api/health` 与打包后的前端静态文件，由 `systemd` 托管常驻。
2. **公网暴露：`bot` (`[REDACTED]`) 现有 Cloudflare Tunnel (`cfd` 容器)**
   - `bot` 上已运行 `cloudflare/cloudflared` 容器 `cfd`（Dashboard 托管 `--token` 模式，位于 Docker `dknet` 网络，已托管 `wiki.kmtea.eu` → `doku`）。
   - 部署时只需验证 `cfd` 容器可直接访问 `http://[REDACTED]:18765`（LAN NAT 路由），随后由用户在 Cloudflare Zero Trust Dashboard 为该 Tunnel 新增一条 Public Hostname（如 `quota.kmtea.eu` → `http://[REDACTED]:18765`）。

---

## 3. 多 Agent 分工与分阶段路线图

采用 **Antigravity (Gemini) ↔ Codex (GPT)** 双引擎协作流（`multi-agent-orchestration` Mode 2）：

| 阶段 | 执行方 | 核心交付物 | 验收门槛 |
|---|---|---|---|
| **Phase 0：后端接口调研与探针** | **GPT (`gpt-6.2-sol`)** via ChatGPT/Codex App（`prompts/01-backend-probe.md`） | `plan/probe-report.md` + `plan/api-contract.draft.md` | 实测 `[REDACTED]` 上 `codex` / `agy` / `workbuddy` 真实返回结构、确认是否含续费日期与赠送积分明细、验证 `bot` `cfd` → `[REDACTED]` 连通性 |
| **Phase 1：接口契约冻结** | **Gemini (Antigravity)** ↔ 用户确认 | `plan/api-contract.md` + `config.example.json` | 确认 Gemini 配额维度映射（如按模型池还是 5h/周），冻结 `/api/quota` JSON Schema 与前后端边界 |
| **Phase 2A：后端实现与部署脚本** | **GPT (`gpt-6.2-sol`)** via ChatGPT/Codex App（`prompts/02-backend-build.md`） | `backend/` 源码、单元测试、脱敏检查、systemd 模板 | `pytest` 全绿（含 pacing 边界用例、缓存单飞、脱敏断言），`[REDACTED]` 实测 `/api/quota` 200 OK |
| **Phase 2B：前端 UI/UX 设计与开发** | **Gemini (Antigravity)**（与 2A 并行） | `frontend/` 源码、4 张卡片 + 品牌 SVG 图标 + 模式切换 + 响应式布局 | Antigravity 内置 `browser` 覆盖桌面/移动端、额度/速度双模式、正常/超 100%/耗尽/报错态视觉 QA |
| **Phase 3：联调、交叉审查与上线** | **GPT (`gpt-6.2-sol`)** 只读审查（`prompts/03-security-review.md`）+ **Gemini** 独立复核 | Review `PASS`、线上服务启动、Cloudflare Tunnel 路由指引 | 无 Blocker 漏洞、无 PII/Token 泄露、公网域名可正常打开看板 |

---

## 4. 下一步动作

1. **现在**：将 `prompts/01-backend-probe.md` 复制到 **ChatGPT / Codex App**（选用 `gpt-6.2-sol`）运行，产出 `plan/probe-report.md` 与 `plan/api-contract.draft.md`。
2. **Phase 0 完成后**：回到 Antigravity 告知我「Phase 0 已完成」，我来复核调研结果、与你确认最终字段映射并冻结 `plan/api-contract.md`，然后同步开启 **前端开发（Gemini）** 与 **后端开发（Prompt 2 → GPT）**。
