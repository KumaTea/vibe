# `xhs-bot` 实施计划书（分阶段落地）

> 更新日期：2026-11-29  
> 目标：在 PVE 非特权 LXC 容器上部署带 Intel DG1 硬件加速的轻量 Linux GUI 容器与有头 Chrome，被动监听指定小红书主号私信转发的笔记卡片，落盘完整元数据至 SQLite，并通过原生 HTTP POST 推送到指定 Telegram 群聊。

---

## 一、最终技术选型与决策理由

### 1. 容器发行版：**Debian 13 (Trixie) 非特权 LXC**（优于 Ubuntu 26.04）
- **内核层无差异**：LXC 共享 PVE 宿主机内核（Intel DG1 使用 `i915` 驱动），Ubuntu 26.04 的“更新内核”优势在 LXC 场景下不存在。
- **用户态图形栈成熟**：Intel DG1 属于 Gen12 (Xe) 架构，Debian 13 内置的 Mesa (`iris` / `anv`) 与 `intel-media-va-driver-non-free` (`iHD`) 对 DG1 硬件渲染与视频解码支持已非常成熟。
- **纯净可控**：全量原生 `.deb`，无 Snap / ESM / cloud-init 冗余组件；BFSU 镜像源（`mirrors.bfsu.edu.cn/debian`）完整可用。

### 2. GUI 与 Intel DG1 加速栈：**Headless Wayland (`labwc`) + `wayvnc` + `noVNC` (`websockify`)**
- **为何放弃 `Xvnc` (TigerVNC)**：传统 `Xvnc` 不支持 DRI3，Chrome 在其下极易退化为 `SwiftShader` 软件渲染。
- **为何选 `labwc` + `wayvnc` + `noVNC`**：
  - `labwc`（Wayland 版 Openbox，窗口可拖拽/最大化，手机和桌面浏览器鼠标操作友好）以 `WLR_BACKENDS=headless` 启动，直接挂载 PVE 透传的 `/dev/dri/card0` 与 `/dev/dri/renderD128`（Intel DG1）进行硬件合成。
  - Chrome 以原生 Wayland (`--ozone-platform=wayland`) 运行，直接调用 Intel DG1 EGL/OpenGL ES/Vulkan 与 VA-API 硬件加速，WebGL 指纹为真实 Intel Mesa DG1，而非 `SwiftShader`。
  - `wayvnc` 仅监听 `127.0.0.1:5900`（规避 `wayvnc` VeNCrypt 与 `noVNC` 握手不兼容问题），由 `websockify` + `noVNC` 在 `0.0.0.0:6080` 提供局域网/Tailscale Web 访问入口（`http://<CONTAINER_IP>:6080/vnc.html`）。
  - 所有组件均来自 Debian 13 官方 APT 源，无需第三方二进制包。

### 3. 浏览器选型：**官方 `google-chrome-stable` (`.deb`) + `apt-mark hold` 锁版本**
- **为什么不选 Firefox**：Firefox 对外部被动网络响应体拦截支持明显弱于 Chrome CDP（标准 WebDriver BiDi 仍缺乏无侵入读取完整响应体能力，Playwright Firefox 依赖定制补丁版而非原版）；且小红书 Web IM 前端及现有开源实测均以 Chrome 为第一兼容目标。
- **为什么不用 Chromium**：官方 Chrome 内置完整专有音视频解码器与更标准的桌面指纹。
- **反检测与解耦配置**：
  - 由 `systemd` 常驻启动在 `labwc` Wayland 会话中；
  - 使用独立目录 `--user-data-dir=/home/<user>/.local/share/chrome-profile` + `--remote-debugging-port=9222`（仅监听 `127.0.0.1:9222`），**不传 `--enable-automation`** → 无“正受到自动测试软件的控制”提示栏，`navigator.webdriver === false`；
  - 人工随时经 noVNC 扫码/操作，重启 Python daemon 不会关闭浏览器窗口。

### 4. 容器规格与网络
- **类型**：Debian 13 非特权 LXC（`unprivileged: 1`, `nesting=1`, `onboot: 1`）
- **资源建议**：4 核 / 4 GB RAM / 20 GB 磁盘起步
- **网络**：国内小红书直连家宽、Telegram/Google 走代理分流
- **GPU 透传**：`dev0: /dev/dri/card0,gid=<video_gid>` 与 `dev1: /dev/dri/renderD128,gid=<render_gid>`

---

## 二、分阶段实施路线

### Phase 1：创建与验证基础设施
1. 在 PVE 上创建 Debian 13 非特权 LXC 容器。
2. 查询容器内 `video` / `render` GID，配置 `/dev/dri/card0` 与 `/dev/dri/renderD128` 透传并重启验证设备权限。
3. 配置 APT 源（`main contrib non-free non-free-firmware`）、时区 `Asia/Shanghai`、中文字体（`fonts-noto-cjk`）、SSH 公钥及普通运行用户 `<user>`（加入 `video,render,sudo`）。
4. 安装图形与加速驱动：`mesa-utils`、`mesa-vulkan-drivers`、`libgl1-mesa-dri`、`intel-media-va-driver-non-free`、`vainfo`、`labwc`、`wlr-randr`、`wayvnc`、`novnc`、`websockify`、`foot`（轻量终端，排障用）。
5. 安装官方 `google-chrome-stable` `.deb` 并执行 `apt-mark hold google-chrome-stable` 锁定版本；安装 `uv` 供后续 Python daemon 使用。
6. 编写并启用 4 个 `systemd` 服务（运行于 `<user>` 用户，严格依赖顺序）：
   - `labwc.service`：`labwc` (`WLR_BACKENDS=headless`，启动后 `wlr-randr` 设虚拟屏分辨率）
   - `wayvnc.service`：`wayvnc` 监听 `127.0.0.1:5900`
   - `novnc.service`：`websockify --web /usr/share/novnc 0.0.0.0:6080 127.0.0.1:5900`
   - `chrome.service`：`google-chrome-stable --ozone-platform=wayland --user-data-dir=... --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 ...`
7. **Phase 1 验收标准**：
   - `vainfo` 与 `eglinfo` 确认使用 Intel DG1 (`iHD` / `Mesa Intel(R) Xe Graphics (DG1)`)；
   - Chrome CDP `http://127.0.0.1:9222/json/version` 可达，实测 WebGL `UNMASKED_RENDERER_WEBGL` 显示 Intel DG1（非 SwiftShader）且 `navigator.webdriver === false`；
   - `http://<CONTAINER_IP>:6080/vnc.html` 可正常访问并展示 Chrome 窗口；
   - 网络出口核验：国内家宽直连，且 `https://api.telegram.org` 可达。

### Phase 2：人工扫码登录与小红书 Web IM 实时抓包验证
1. 通过浏览器打开 `http://<CONTAINER_IP>:6080/vnc.html`，在 Chrome 中访问 `https://www.xiaohongshu.com/chat` 并用专用小号 App 扫码登录。
2. 主号与小号互关后，主号向小号分别转发 1 条图文笔记与 1 条视频笔记。
3. 使用只读被动 CDP 探针确认：
   - 主号的 24 位 hex `user_id`；
   - `/api/im/web/messages/history` 中图文/视频卡片的 `content_type` 与双层 JSON 实际字段；
   - `wss://apppush-rws.xiaohongshu.com/rwp` WebSocket 实时推送帧结构。

### Phase 3：开发与部署极简 Python 中继 Daemon
1. 代码结构（仅依赖轻量 `websockets` + Python 标准库 `urllib`/`sqlite3`）：
   - **纯 CDP 被动客户端**：直连 `ws://127.0.0.1:9222/...`，仅订阅 `Network` / `Page` 域拦截 `messages/history` XHR 及 `apppush-rws` WS 推送帧，**绝不调用 `Runtime.enable` 或注入脚本**。
   - **消息解析与幂等去重**：仅处理 `sender_id in ALLOWED_SENDER_ID` 的消息；按 `msg_id` 主键落盘至 SQLite (`/var/lib/xhs-bot/messages.db`)，保留 `note_id`、`xsec_token`、`xsec_source`、`title`、`author`、`created_at`、`raw_json`、`tg_sent_at`（为未来存档模块提供标准数据表）。
   - **原生 Telegram HTTP 推送**：使用 Bot Token 直调 `POST https://api.telegram.org/bot<TOKEN>/sendMessage` 与 `editMessageText`；内置退避重试。
   - **掉线/风控熔断告警**：检测到接口 500 / 登录失效 / 连续异常时先触发节流刷新自愈，连续异常则立即熔断暂停刷新，向 Telegram 告警频道发送掉线告警并附带 noVNC 链接。
2. 托管为 `xhs-daemon.service` (`systemd`)，与 Chrome 服务解耦，重启 daemon 不影响浏览器登录态。

### Phase 4：端到端验收与运维文档
1. 实测主号转发图文 + 视频笔记 + 评论卡片 + 附言 → 毫秒级/秒级推送至 Telegram 群聊。
2. 验证重启 `xhs-daemon`、重启容器后的自动恢复与去重幂等（不重复推送历史卡片）。
3. 整理运维手册与日常排查命令。
