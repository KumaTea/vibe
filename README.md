# vibe

Vibe Coding 小项目合集。

本仓库 **面向 AI Agent 开源** ：
这个 repo 主要开源原始 prompts，即保留需求以及完整的对话过程。
本项目的推荐使用方式是把链接贴给AI，让其阅读 `For Agents` 一节（如有提供），或原始对话过程，然后根据自己的实际需求及软硬件配置复刻一份。
当然，本项目也会开放源码，可作为参考与对照。

至少在本 README 会保证人类编写。

## 项目列表

- [`ladis-ups-daemon`](ladis-ups-daemon/): 雷迪司 (LADIS) UPS, 改写原版 Java 的 ViewPower 监控后端，使用 Rust 轻量替代，内存占用从 1.4GB 降至 0.4MB 内存占用
- [`xhs-bot`](xhs-bot/): 小红书私信转发机器人 (当前只转发至 Telegram), Chrome CDP + WebSocket
- [`ai-quota`](ai-quota/): AI Harness 额度看板, ChatGPT / Gemini / ~Claude~ / WorkBuddy, 以及消耗速度
- [`HarnessCleaner`](HarnessCleaner/): 复刻 [WorkBuddyGuard](https://www.zhihu.com/question/2049048570800628238/answer/2094473935928686448) 的文件关联净化工具
