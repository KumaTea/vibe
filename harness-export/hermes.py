#!/usr/bin/env python3
"""导出 Hermes Agent 会话历史到可读 Markdown（纯标准库）。

直接读取 ~/.hermes/state.db（只读打开，遇锁自动复制到临时目录读取）。
默认导出全部非 cron 会话；可按 --source / --session / --include-cron 过滤。

用法示例:
    python hermes.py                   # 全部非 cron 会话 → hermes-export.md
    python hermes.py --split           # 按会话拆分到 hermes-export/ + INDEX.md
    python hermes.py --list            # 只列出会话
    python hermes.py --source telegram # 只导 telegram 会话
    python hermes.py -u                # 只导用户消息
    python hermes.py --full            # 附带思考与工具调用/结果
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from _common import (
    Event,
    Session,
    apply_full_flag,
    build_parser,
    clean_argv,
    matches_workspace,
    open_sqlite_ro,
    output_sessions,
    parse_ts,
    target_path_variants,
)

DEFAULT_DB = Path.home() / ".hermes" / "state.db"


def _parse_tool_calls(raw: Any) -> list[dict[str, Any]]:
    if not raw:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        fn = item.get("function") if isinstance(item.get("function"), dict) else {}
        name = fn.get("name") or item.get("name") or "?"
        args = fn.get("arguments") if "arguments" in fn else item.get("arguments")
        out.append({"name": str(name), "args": args})
    return out


def collect(
    *,
    db_path: Path | None = None,
    workspace: str | Path | None = None,
    include_subfolders: bool = False,
    source: str | None = None,
    include_cron: bool = False,
    session_prefix: str | None = None,
) -> list[Session]:
    db = db_path or DEFAULT_DB
    if not db.is_file():
        return []

    try:
        conn = open_sqlite_ro(db, prefix="hermesexport-")
        cols = ["id", "source", "model", "title", "started_at", "ended_at", "cwd"]
        rows = [
            dict(zip(cols, r))
            for r in conn.execute(f"select {','.join(cols)} from sessions order by started_at asc, id asc")
        ]
    except sqlite3.Error:
        return []

    targets = target_path_variants(workspace)[1] if workspace is not None else set()

    filtered: list[dict] = []
    for s in rows:
        sid = str(s["id"])
        src = str(s.get("source") or "")
        if session_prefix:
            if not sid.startswith(session_prefix):
                continue
        else:
            if source:
                if src.lower() != source.lower():
                    continue
            elif not include_cron and src.lower() == "cron":
                continue
            if targets:
                if not matches_workspace(s.get("cwd"), targets, include_subfolders=include_subfolders):
                    continue
        filtered.append(s)

    mcols = ["role", "content", "tool_calls", "tool_name", "timestamp", "reasoning", "reasoning_content"]
    sessions: list[Session] = []
    for s in filtered:
        try:
            mrows = conn.execute(
                f"select {','.join(mcols)} from messages where session_id = ? order by id asc",
                (s["id"],),
            ).fetchall()
        except sqlite3.Error:
            continue
        events: list[Event] = []
        model = str(s.get("model") or "")
        for r in mrows:
            m = dict(zip(mcols, r))
            role = m.get("role")
            ts = parse_ts(m.get("timestamp"))
            if role == "user":
                txt = (m.get("content") or "").strip()
                if txt:
                    events.append(Event(kind="user", ts=ts, text=txt))
            elif role == "assistant":
                think = (m.get("reasoning") or m.get("reasoning_content") or "").strip()
                if think:
                    events.append(Event(kind="thinking", ts=ts, text=think))
                txt = (m.get("content") or "").strip()
                if txt:
                    events.append(Event(kind="assistant", ts=ts, text=txt, model=model))
                for call in _parse_tool_calls(m.get("tool_calls")):
                    events.append(Event(kind="tool_use", ts=ts, name=call["name"], args=call["args"]))
            elif role == "tool":
                tname = str(m.get("tool_name") or "tool")
                events.append(Event(kind="tool_result", ts=ts, name=tname, text=(m.get("content") or "").strip()))

        if not events:
            continue
        src = str(s.get("source") or "-")
        sessions.append(Session(
            id=str(s["id"]),
            title=str(s.get("title") or "").strip(),
            created=parse_ts(s.get("started_at")),
            updated=parse_ts(s.get("ended_at")),
            workspaces=[str(s["cwd"])] if s.get("cwd") else [],
            model=model,
            events=events,
            notes=[f"source: `{src}`"],
            list_tag=src,
            source="Hermes",
        ))
    conn.close()
    return sessions


def main() -> None:
    clean_argv()
    ap = build_parser(
        "Hermes", "hermes",
        "导出 Hermes Agent 会话历史（按会话创建时间排序）。",
        workspace_scoped=False,
    )
    ap.add_argument("--source", default=None, help="按来源过滤（如 telegram / weixin / cli / cron）")
    ap.add_argument("--include-cron", action="store_true", help="包含 cron 定时任务会话（默认跳过）")
    ap.add_argument("--db", default=None, help=f"Hermes state.db 路径，默认 {DEFAULT_DB}")
    args = ap.parse_args()
    apply_full_flag(args)

    db = Path(args.db).expanduser() if args.db else DEFAULT_DB
    if not db.is_file():
        sys.exit(f"找不到 Hermes 数据库：{db}（可用 --db 指定）")

    sessions = collect(
        db_path=db,
        source=args.source,
        include_cron=args.include_cron,
        session_prefix=args.session,
    )
    if not sessions:
        sys.exit("未找到匹配的 Hermes 会话。")

    if args.source:
        scope_desc = f"source=`{args.source}`"
    elif args.include_cron:
        scope_desc = "全部会话（含 cron）"
    else:
        scope_desc = "全部非 cron 会话"

    output_sessions("Hermes", "hermes", scope_desc, sessions, args)


if __name__ == "__main__":
    main()
