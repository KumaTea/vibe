#!/usr/bin/env python3
"""导出 Claude Code Desktop 会话历史到可读 Markdown（纯标准库）。

结合桌面端 claude-code-sessions/local_*.json 元数据（侧边栏标题、归档状态、起止时间）
与 ~/.claude/projects/<project>/<cliSessionId>.jsonl 完整对话记录，并保留原始自动生成标题。

用法示例:
    python cc_desktop.py               # 当前目录 → cc-desktop-export.md
    python cc_desktop.py --split       # 按会话拆分到 cc-desktop-export/ + INDEX.md
    python cc_desktop.py --list        # 只列出会话
    python cc_desktop.py -u            # 只导用户消息
    python cc_desktop.py --full        # 附带思考、工具调用与系统标签
    python cc_desktop.py --since 2026-10-01 --no-archived
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

from _claude import CLAUDE_DIR, parse_transcript_files
from _common import (
    Session,
    apply_full_flag,
    build_parser,
    clean_argv,
    matches_workspace,
    output_sessions,
    parse_ts,
    target_path_variants,
)


def desktop_data_dirs() -> list[Path]:
    """Locate folders holding `claude-code-sessions` (Store/MSIX, classic Windows, macOS, Linux)."""
    env = os.environ
    roots: list[Path] = []
    local, roaming = env.get("LOCALAPPDATA"), env.get("APPDATA")
    if local:
        roots += sorted(Path(local).glob("Claude-Data/*")) + [Path(local) / "Claude"]
        roots += sorted(Path(local).glob("Packages/Claude_*/LocalCache/Roaming/Claude"))
    if roaming:
        roots.append(Path(roaming) / "Claude")
    home = Path.home()
    roots += [home / "Library/Application Support/Claude", home / ".config/Claude"]
    return [r for r in roots if (r / "claude-code-sessions").is_dir()]


def collect(
    *,
    workspace: str | Path | None = None,
    all_workspaces: bool = False,
    include_subfolders: bool = False,
    session_prefix: str | None = None,
    data_dir: Path | None = None,
    keep_system: bool = False,
    since: str | None = None,
    no_archived: bool = False,
    consumed_cli_ids: set[str] | None = None,
) -> list[Session]:
    roots = [data_dir] if data_dir else desktop_data_dirs()
    all_metas: list[dict] = []
    for root in roots:
        sdir = root / "claude-code-sessions"
        if not sdir.is_dir():
            continue
        for p in sorted(sdir.rglob("local_*.json")):
            try:
                all_metas.append(json.loads(p.read_text(encoding="utf-8", errors="replace")))
            except (OSError, ValueError):
                continue
    if not all_metas:
        return []

    if session_prefix:
        metas = [
            m for m in all_metas
            if str(m.get("sessionId") or "").startswith(session_prefix)
            or str(m.get("cliSessionId") or "").startswith(session_prefix)
        ]
    elif all_workspaces:
        metas = all_metas
    else:
        _, targets, _ = target_path_variants(workspace)
        metas = [
            m for m in all_metas
            if matches_workspace(m.get("originCwd") or m.get("cwd"), targets, include_subfolders=include_subfolders)
        ]

    if since:
        cutoff = datetime.fromisoformat(since).timestamp() * 1000
        metas = [m for m in metas if (m.get("createdAt") or 0) >= cutoff]
    if no_archived:
        metas = [m for m in metas if not m.get("isArchived")]

    proj_root = CLAUDE_DIR / "projects"
    proj_dirs = [d for d in sorted(proj_root.iterdir()) if d.is_dir()] if proj_root.is_dir() else []

    sessions: list[Session] = []
    for m in metas:
        tids = [i for i in ([*(m.get("priorCliSessionIds") or []), m.get("cliSessionId")]) if i]
        paths: list[Path] = []
        for tid in tids:
            hit = next((d / f"{tid}.jsonl" for d in proj_dirs if (d / f"{tid}.jsonl").is_file()), None)
            if hit:
                paths.append(hit)
        if not paths:
            continue
        events, tmeta = parse_transcript_files(paths, keep_system=keep_system, drop_housekeeping=False)
        if not events:
            continue
        if consumed_cli_ids is not None:
            consumed_cli_ids.update(str(i) for i in tids)

        sid = str(m.get("sessionId") or m.get("cliSessionId") or paths[-1].stem)
        cli_id = str(m.get("cliSessionId") or "")
        notes: list[str] = []
        if cli_id and cli_id != sid:
            notes.append(f"transcript: `{cli_id}`")
        if m.get("isArchived"):
            notes.append("状态: archived")
        ws = [w for w in (m.get("originCwd") or m.get("cwd"),) if w]

        sessions.append(Session(
            id=sid,
            title=str(m.get("title") or tmeta["title"] or "").strip(),
            original_title=tmeta["original_title"],
            created=parse_ts(m.get("createdAt")) or tmeta["created"],
            updated=parse_ts(m.get("lastActivityAt")) or tmeta["updated"],
            workspaces=ws,
            model=str(m.get("model") or tmeta["model"] or ""),
            events=events,
            notes=notes,
            source="Claude Desktop",
        ))
    return sessions


def main() -> None:
    clean_argv()
    ap = build_parser(
        "Claude Desktop", "cc-desktop",
        "导出 Claude Code Desktop 会话历史（按会话创建时间排序）。",
        workspace_scoped=True, has_system=True, default_data_dir="自动检测",
    )
    ap.add_argument("--since", default=None, help="仅导出指定日期（YYYY-MM-DD）及之后创建的会话")
    ap.add_argument("--no-archived", action="store_true", help="跳过已归档会话")
    args = ap.parse_args()
    apply_full_flag(args, has_system=True)

    data_dir = Path(args.data_dir).expanduser() if args.data_dir else None
    if data_dir and not (data_dir / "claude-code-sessions").is_dir():
        sys.exit(f"找不到 claude-code-sessions 目录：{data_dir}")
    if not data_dir and not desktop_data_dirs():
        sys.exit("未检测到 Claude Desktop 数据目录（可用 --data-dir 指定）。")

    sessions = collect(
        workspace=args.workspace,
        all_workspaces=args.all,
        include_subfolders=args.include_subfolders,
        session_prefix=args.session,
        data_dir=data_dir,
        keep_system=args.system,
        since=args.since,
        no_archived=args.no_archived,
    )
    if not sessions:
        if args.session:
            sys.exit(f"未找到 ID 以 {args.session} 开头的 Claude Desktop 会话。")
        target, _, _ = target_path_variants(args.workspace)
        sys.exit(f"未找到匹配工作区 {target} 的 Claude Desktop 会话（可用 -w 指定工作区，或 --all 导出全部）。")

    if args.all:
        scope_desc = "全部工作区"
    else:
        target, _, _ = target_path_variants(args.workspace)
        scope_desc = f"`{target}`"

    output_sessions("Claude Desktop", "cc-desktop", scope_desc, sessions, args)


if __name__ == "__main__":
    main()
