# 架构设计讨论：专用 GUI 容器 + 浏览器选型 + 极简中继架构

> 日期：2026-11-29  
> 状态：架构选型讨论稿（最终落地选型见 [plan.md](plan.md)）

---

## 一、已确定的需求与约束

1. **交互方式**：保留小红书 App 内原生「分享 → 私信转发给专用小号」流程（不采用系统分享/快捷指令替代）。
2. **运行形态**：在 PVE 上新建**专用非特权 Linux LXC 容器**运行**有头浏览器**，内置 GUI 与远程访问（VNC / noVNC），方便人工直接打开操作扫码登录与排障。
3. **Telegram 出口**：不引入 Telegram Bot 框架库，直接使用 Bot Token 发起原生 HTTP POST 请求至 `https://api.telegram.org/bot<TOKEN>/sendMessage`。
4. **未来扩展**：仅做转发 MVP，但本地 SQLite 完整落盘卡片元数据（`msg_id`、`sender_id`、`note_id`、`xsec_token`、`xsec_source=app_share`、`title`、`author`、`raw_json`），为后续即时/异步读取与下载存档留出接口。

---

## 二、核心选型对比

### 1. 容器 Linux 发行版选型

- **推荐：`Debian 13 (Trixie)` 非特权 LXC**（建议配置：2–4 核 / 2–4 GB RAM / 16 GB 磁盘）
  - **核心理由**：
    1. **无 Snap 陷阱**：Ubuntu 24.04/26.04 的 `chromium` 默认强制走 Snap，在非特权 LXC 内常触发 AppArmor/squashfuse 权限问题；Debian 13 全部原生 `.deb`，无论装 `google-chrome-stable` 还是 `chromium` 都干净利落。
    2. **库版本现代且稳定**：Wayland/Mesa/noVNC、GTK/NSS 与现代浏览器及 Python `uv` 完美兼容。
    3. **非特权隔离**：彻底告别 Redroid 那种特权容器的安全风险。

### 2. 轻量 GUI 与远程登录方案

- **初版候选：`TigerVNC (Xvnc)` + `Openbox` + `noVNC (websockify)`**（均由 `systemd` 托管）
  - `Xvnc` 单进程替代 `Xvfb + x11vnc`，资源开销极低，但传统 `Xvnc` 不支持 DRI3，容易退化为 `SwiftShader` 软件渲染。
  - **可选加分项（最终采纳）**：把 PVE 的 Intel DG1 渲染节点（`/dev/dri/card0`、`/dev/dri/renderD128`）以非特权方式透传给 LXC，改用 **Headless Wayland (`labwc`) + `wayvnc` + `noVNC`**，让浏览器 WebGL 使用真实 Mesa/Intel 硬件渲染而非 `SwiftShader`，指纹更接近真实桌面机。

### 3. 浏览器选型、版本策略与控制架构（重点）

#### 先厘清：Chrome 136–145+ 的新限制到底影响了什么？
经核查 2025–2026 年 Chromium/Chrome 变更：
1. **Chrome 136+ 禁用默认 Profile 的 `--remote-debugging-port`**：仅限制指向默认目录 `~/.config/google-chrome` 的调试端口；**只要显式传入独立 `--user-data-dir`（如 `/home/<user>/.local/share/chrome-profile`），CDP 调试端口在最新稳定版 Chrome 上依然完全正常工作**。
2. **Chrome 137–142 移除品牌版 Chrome 的 `--load-extension` 参数**：仅影响命令行加载未打包扩展。本项目**不依赖任何浏览器扩展**，零影响。
3. **顶部“正受到自动测试软件的控制”提示栏 & `navigator.webdriver = true`**：
   - 这不是新版 Chrome 强制新增的，而是由 `--enable-automation` 参数（或 `--remote-debugging-pipe`）触发的。
   - **只要不传 `--enable-automation`**（普通方式启动 Chrome + 自定义 `--user-data-dir` + `--remote-debugging-port=9222`），**完全没有受控提示栏，且 `navigator.webdriver` 为 `false`**。
4. **为什么不建议故意选过老的版本（如 Chrome 120/130）？**
   - 过旧的 UA 与 JS 引擎反而容易在小众指纹上显眼，或与小红书持续更新的 Web IM 前端产生兼容问题。
   - **正确策略是“选现代稳定版 + `apt-mark hold` 锁定版本”**：部署验通后冻结版本，杜绝后台自动升级突然引入破坏性变更。

#### 三套浏览器 + 控制方式对比

| 方案 | 浏览器 | 控制 / 拦截方式 | 优势 | 取舍 |
|---|---|---|---|---|
| **方案 1（推荐）** | **官方 `.deb` 版 `google-chrome-stable`**（部署后 `apt-mark hold` 锁版本） | Chrome 独立由 `systemd` 启动（带 `--user-data-dir` + `--remote-debugging-port=9222`，**无 `--enable-automation`**）；Python daemon 通过 **纯 CDP 被动订阅 `Network`（不调用 `Runtime.enable`）** 挂载读取 | ① 指纹最真实（官方 Chrome 完整编解码器与标准 TLS/JS 栈）<br>② **无顶部受控提示栏**，`navigator.webdriver=false`<br>③ **人机解耦**：随时进 noVNC 扫码/操作，重启 Python daemon 不会关闭浏览器窗口<br>④ 纯 CDP 被动监听 `Network` 连 `Runtime.enable` 特征都不会泄露 | 需要 daemon 自行实现 CDP 监听与 WS 帧解析 |
| **方案 2** | **Debian 13 原生 `chromium`（`.deb` 锁版本）** | **Patchright** `launch_persistent_context` | 全开源 APT 源；Patchright 原生屏蔽 `--enable-automation` 与 `Runtime.enable` 泄露，API 与 Playwright 一致 | Chromium 缺少 Chrome 专有媒体解码器，指纹略逊于官方 Chrome；重启 daemon 会连带重启浏览器 |
| **方案 3** | Playwright 自带 Chromium / Chrome for Testing | 原生 Playwright (`ignore_default_args=["--enable-automation"]`) | 与部分开源实现路径一致 | Chrome for Testing 有测试版指纹特征；原生 Playwright 会发 `Runtime.enable` |

### 4. 网络分流（关键落地细节）

- **小红书流量（浏览器）**：必须走**纯净家宽直连**，不能走代理/机房 IP（否则笔记页/接口易触发 `/404/sec_*`）。
- **Telegram Bot API（`api.telegram.org`）**：国内直连不可达。
  - 若容器网关已配置「国内直连 + Telegram 走代理」分流规则，则零配置天然满足；
  - 若希望更彻底隔离（容器默认路由纯国内直连），则只需在 Python daemon 发 Telegram HTTP 请求时单独指定代理即可。
