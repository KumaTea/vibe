#!/usr/bin/env python3
"""一键导出当前目录（或指定工作区）下所有已安装 harness 的会话记录。

自动遍历 WorkBuddy / Antigravity / Codex / Claude Desktop / Claude Code / Hermes，
静默跳过数据目录不存在或当前项目无会话记录的 harness，并自动去重 Claude Desktop 与 CLI 的共享记录。

用法示例:
    python all.py                      # 当前目录全部 harness → chat-export.md
    python all.py --split              # 按会话拆分到 chat-export/ + INDEX.md
    python all.py --list               # 列出当前目录所有 harness 的会话
    python all.py -u                   # 只导用户消息
    python all.py --full               # 附带思考、工具调用、协作/系统消息
    python all.py -w Z:\\work\\proj      # 指定工作区
    python all.py --only wb,agy,codex  # 仅包含指定 harness
"""

from __future__ import annotations

import sys

import agy
import cc
import cc_desktop
import codex
import hermes
import wb
from _common import (
    Session,
    apply_full_flag,
    build_parser,
    clean_argv,
    output_sessions,
    target_path_variants,
)

ALL_HARNESSES = ("wb", "agy", "codex", "cc_desktop", "cc", "hermes")


def main() -> None:
    clean_argv()
    ap = build_parser(
        "全部工具", "chat",
        "一键导出当前目录下所有 harness 的会话记录（静默跳过无记录的 harness）。",
        workspace_scoped=True, has_system=True, has_injected=True,
    )
    ap.add_argument(
        "--only", default=None,
        help=f"仅导出指定的 harness（逗号分隔，可选：{','.join(ALL_HARNESSES)}）",
    )
    ap.add_argument("--subagents", action="store_true", help="同时导出子代理会话（WorkBuddy / Antigravity / Codex）")
    args = ap.parse_args()
    apply_full_flag(args, has_system=True, has_injected=True)

    if args.only:
        enabled = [x.strip().lower() for x in args.only.split(",") if x.strip()]
        invalid = [x for x in enabled if x not in ALL_HARNESSES]
        if invalid:
            sys.exit(f"未知的 harness：{', '.join(invalid)}（可选：{', '.join(ALL_HARNESSES)}）")
    else:
        enabled = list(ALL_HARNESSES)

    sessions: list[Session] = []
    consumed_cc_ids: set[str] = set()

    if "wb" in enabled:
        sessions.extend(wb.collect(
            workspace=args.workspace,
            all_workspaces=args.all,
            include_subfolders=args.include_subfolders,
            session_prefix=args.session,
            keep_system=args.system,
            include_subagents=args.subagents,
        ))

    if "agy" in enabled:
        sessions.extend(agy.collect(
            workspace=args.workspace,
            all_workspaces=args.all,
            include_subfolders=args.include_subfolders,
            session_prefix=args.session,
            include_subagents=args.subagents,
        ))

    if "codex" in enabled:
        sessions.extend(codex.collect(
            workspace=args.workspace,
            all_workspaces=args.all,
            include_subfolders=args.include_subfolders,
            session_prefix=args.session,
            include_subagents=args.subagents,
        ))

    if "cc_desktop" in enabled:
        sessions.extend(cc_desktop.collect(
            workspace=args.workspace,
            all_workspaces=args.all,
            include_subfolders=args.include_subfolders,
            session_prefix=args.session,
            keep_system=args.system,
            consumed_cli_ids=consumed_cc_ids,
        ))

    if "cc" in enabled:
        sessions.extend(cc.collect(
            workspace=args.workspace,
            all_workspaces=args.all,
            include_subfolders=args.include_subfolders,
            session_prefix=args.session,
            keep_system=args.system,
            skip_ids=consumed_cc_ids,
        ))

    if "hermes" in enabled:
        sessions.extend(hermes.collect(
            workspace=None if (args.all or args.session) else (args.workspace or "."),
            include_subfolders=args.include_subfolders,
            session_prefix=args.session,
        ))

    if not sessions:
        if args.session:
            sys.exit(f"未在任何 harness 中找到 ID 以 {args.session} 开头的会话。")
        target, _, _ = target_path_variants(args.workspace)
        sys.exit(f"未在任何 harness 中找到匹配工作区 {target} 的会话（可用 -w 指定工作区，或 --all 导出全部）。")

    if args.all:
        scope_desc = "全部工作区"
    else:
        target, _, _ = target_path_variants(args.workspace)
        scope_desc = f"`{target}`"

    output_sessions("全平台", "chat", scope_desc, sessions, args, show_source=True)


if __name__ == "__main__":
    main()
