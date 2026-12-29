#!/usr/bin/env python3
"""导出 WorkBuddy 会话记录到可读 Markdown（纯标准库）。

用法示例:
    python wb.py                       # 当前目录 → wb-export.md
    python wb.py --split               # 按会话拆分到 wb-export/ + INDEX.md
    python wb.py --list                # 只列出会话
    python wb.py -u                    # 只导用户消息
    python wb.py --full                # 附带深度思考、工具调用、协作/通知消息
    python wb.py -w Z:\\work\\proj       # 指定工作区（兼容 NAS 映射盘与 UNC 路径）
    python wb.py --all                 # 导出全部项目
    python wb.py -o -                  # 输出到标准输出
"""

from __future__ import annotations

import html
import json
import os
import re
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
    read_jsonl,
    strip_win_prefix,
    target_path_variants,
)

DEFAULT_DATA_DIR = Path.home() / ".workbuddy" / "projects"

_SYSTEM_REMINDER_RE = re.compile(r"<system-reminder\b[^>]*>.*?</system-reminder>", re.S | re.I)
_USER_QUERY_RE = re.compile(r"<user_query>(.*?)</user_query>", re.S | re.I)
_TEAMMATE_RE = re.compile(r"<teammate-message\b([^>]*)>(.*?)</teammate-message>", re.S | re.I)
_TASK_NOTIF_RE = re.compile(r"<task-notification\b[^>]*>(.*?)</task-notification>", re.S | re.I)
_ATTR_RE = re.compile(r'([\w-]+)\s*=\s*"([^"]*)"')
_SUMMARY_RE = re.compile(r"<summary>(.*?)</summary>", re.S | re.I)
_STATUS_RE = re.compile(r"<status>(.*?)</status>", re.S | re.I)
_TASK_TAIL_RE = re.compile(
    r"(?:^|\n)Use the TaskOutput tool with task_id=.*|(?:\n|^)\[SYSTEM NOTIFICATION\s*-\s*NOT USER INPUT\].*",
    re.S | re.I,
)


def encode_project(path: Path | str) -> str:
    """Encode local or UNC path to WorkBuddy project folder name (case-insensitive).

    Examples:
        D:\\work\\my-project         -> d-work-my-project
        \\\\fileserver\\share\\proj   -> fileserver-share-proj
    """
    p = strip_win_prefix(os.path.abspath(str(path))).replace("\\", "/").strip("/")
    if len(p) > 1 and p[1] == ":":
        p = p[0] + p[2:]
    return p.replace("/", "-")


def _dir_cwd(d: Path) -> str:
    for f in sorted(d.glob("*.jsonl"))[:3]:
        for i, rec in enumerate(read_jsonl(f)):
            if i > 60:
                break
            if rec.get("cwd"):
                return str(rec["cwd"])
    return ""


def _find_project_dirs(
    root: Path,
    workspace: str | Path | None,
    include_subfolders: bool,
) -> list[Path]:
    if not root.is_dir():
        return []
    _, target_norms, raw_variants = target_path_variants(workspace)
    target_encoded = {encode_project(r).lower() for r in raw_variants}

    found: list[Path] = []
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        if d.name.lower() in target_encoded:
            found.append(d)
            continue
        dcwd = _dir_cwd(d)
        if dcwd and matches_workspace(dcwd, target_norms, include_subfolders=include_subfolders):
            found.append(d)
    return found


def _block_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    parts: list[str] = []
    if isinstance(content, list):
        for b in content:
            if not isinstance(b, dict):
                continue
            t = b.get("type")
            if t in ("input_text", "output_text", "text"):
                parts.append(b.get("text") or "")
            elif t in ("thinking", "reasoning_text"):
                parts.append(b.get("text") or b.get("thinking") or "")
            elif t == "input_image":
                parts.append("[图片]")
    return "\n".join(p for p in parts if p)


def _tag(regex: re.Pattern[str], text: str) -> str:
    m = regex.search(text)
    return html.unescape(m.group(1)).strip() if m else ""


def _split_user(raw: str, keep_system: bool = False, is_meta: bool = False) -> tuple[str, list[dict[str, str]]]:
    injected: list[dict[str, str]] = []
    for attrs, body in _TEAMMATE_RE.findall(raw):
        d = dict(_ATTR_RE.findall(attrs))
        injected.append({
            "kind": "协作消息",
            "label": html.unescape(d.get("teammate_id") or d.get("from") or "?"),
            "summary": html.unescape(d.get("summary") or ""),
            "body": html.unescape(body.strip()),
        })
    has_task_notif = False
    for body in _TASK_NOTIF_RE.findall(raw):
        has_task_notif = True
        injected.append({
            "kind": "任务通知",
            "label": _tag(_STATUS_RE, body) or "?",
            "summary": _tag(_SUMMARY_RE, body),
            "body": body.strip(),
        })

    rest = _TASK_NOTIF_RE.sub("", _TEAMMATE_RE.sub("", raw))
    if keep_system:
        return rest.strip(), injected
    if is_meta:
        return "", injected
    rest = _SYSTEM_REMINDER_RE.sub("", rest)
    hits = [m.strip() for m in _USER_QUERY_RE.findall(rest) if m.strip()]
    if hits:
        return "\n\n".join(hits), injected
    if has_task_notif:
        rest = _TASK_TAIL_RE.sub("", rest)
    return rest.strip(), injected


def _output_text(out: Any) -> str:
    if isinstance(out, str):
        return out
    if isinstance(out, list):
        return _block_text(out)
    if isinstance(out, dict):
        if out.get("type") in ("text", "input_text", "output_text"):
            return out.get("text") or ""
        return json.dumps(out, ensure_ascii=False, indent=2)
    return str(out or "")


def _load_db_titles(root: Path) -> dict[str, str]:
    """Read user-customized/current session titles from ~/.workbuddy/workbuddy.db."""
    db = root.parent / "workbuddy.db"
    if not db.is_file():
        return {}
    out: dict[str, str] = {}
    try:
        conn = open_sqlite_ro(db, prefix="wbexport-")
        for sid, title, custom in conn.execute("select id, title, custom_title from sessions"):
            t = (custom or title or "").strip()
            if sid and t:
                out[str(sid)] = t
        conn.close()
    except sqlite3.Error:
        pass
    return out


def _load_session(
    sid: str,
    path: Path,
    *,
    db_title: str = "",
    keep_system: bool = False,
    include_subagents: bool = False,
) -> Session | None:
    recs: list[tuple[int, dict]] = list(enumerate(read_jsonl(path)))
    if not recs:
        return None
    recs.sort(key=lambda pair: (pair[1].get("timestamp") or 0, pair[0]))

    stamps = [parse_ts(r.get("timestamp")) for _, r in recs]
    stamps = [s for s in stamps if s]
    try:
        mtime = parse_ts(path.stat().st_mtime)
    except OSError:
        mtime = None
    created = min(stamps) if stamps else mtime
    updated = max(stamps) if stamps else mtime

    ai_title = ""
    cwds: list[str] = []
    cwds_seen: set[str] = set()
    events: list[Event] = []
    model = ""

    for _, r in recs:
        if r.get("cwd"):
            c = str(r["cwd"])
            if c not in cwds_seen:
                cwds_seen.add(c)
                cwds.append(c)

        t = r.get("type")
        ts = parse_ts(r.get("timestamp"))

        if t == "ai-title" and r.get("aiTitle"):
            ai_title = str(r["aiTitle"]).strip()

        elif t == "message":
            role = r.get("role")
            body = _block_text(r.get("content"))
            if role == "user":
                is_meta = bool((r.get("providerData") or {}).get("isMeta"))
                text, injected = _split_user(body, keep_system=keep_system, is_meta=is_meta)
                if text:
                    events.append(Event(kind="user", ts=ts, text=text))
                for m in injected:
                    tail = f" · {m['summary']}" if m["summary"] and m["kind"] == "协作消息" else ""
                    meta = f"{m['kind']} · {m['label']}{tail}"
                    body_txt = m["body"] if m["kind"] == "协作消息" else (m["summary"] or m["body"])
                    events.append(Event(kind="injected", ts=ts, name=m["label"], meta=meta, text=html.unescape(body_txt)))
            elif role == "assistant":
                text = body.strip()
                if text:
                    pd = r.get("providerData") or {}
                    m_name = str(pd.get("requestModelName") or pd.get("model") or "")
                    if m_name:
                        model = m_name
                    events.append(Event(kind="assistant", ts=ts, text=text, model=m_name))

        elif t == "reasoning":
            raw = _block_text(r.get("rawContent")) or _block_text(r.get("content"))
            if raw.strip():
                events.append(Event(kind="thinking", ts=ts, text=raw.strip()))

        elif t == "function_call":
            events.append(Event(kind="tool_use", ts=ts, name=str(r.get("name") or "?"), args=r.get("arguments")))

        elif t == "function_call_result":
            events.append(Event(kind="tool_result", ts=ts, name=str(r.get("name") or "?"), text=_output_text(r.get("output"))))

    subagents: list[Session] = []
    if include_subagents:
        sub_dir = path.with_suffix("") / "subagents"
        if sub_dir.is_dir():
            for f in sorted(sub_dir.glob("*.jsonl")):
                child = _load_session(f.stem, f, keep_system=keep_system, include_subagents=False)
                if child:
                    subagents.append(child)

    return Session(
        id=sid,
        title=db_title or ai_title,
        original_title=ai_title,
        created=created,
        updated=updated,
        workspaces=cwds,
        model=model,
        events=events,
        subagents=subagents,
        source="WorkBuddy",
    )


def collect(
    *,
    workspace: str | Path | None = None,
    all_workspaces: bool = False,
    include_subfolders: bool = False,
    session_prefix: str | None = None,
    data_dir: Path | None = None,
    project_dir: Path | None = None,
    keep_system: bool = False,
    include_subagents: bool = False,
) -> list[Session]:
    root = data_dir or DEFAULT_DATA_DIR
    if project_dir:
        dirs = [project_dir] if project_dir.is_dir() else []
    elif all_workspaces or session_prefix:
        dirs = [d for d in sorted(root.iterdir()) if d.is_dir()] if root.is_dir() else []
    else:
        dirs = _find_project_dirs(root, workspace, include_subfolders)

    if not dirs:
        return []
    db_titles = _load_db_titles(root)

    sessions: list[Session] = []
    for d in dirs:
        for f in sorted(d.glob("*.jsonl")):
            if session_prefix and not f.stem.startswith(session_prefix):
                continue
            s = _load_session(
                f.stem, f,
                db_title=db_titles.get(f.stem, ""),
                keep_system=keep_system,
                include_subagents=include_subagents,
            )
            if s:
                sessions.append(s)
    return sessions


def main() -> None:
    clean_argv()
    ap = build_parser(
        "WorkBuddy", "wb",
        "导出 WorkBuddy 会话记录（按会话创建时间排序）。",
        workspace_scoped=True, has_system=True, has_injected=True,
        default_data_dir=DEFAULT_DATA_DIR,
    )
    ap.add_argument("--subagents", action="store_true", help="同时导出子代理会话记录")
    ap.add_argument("--project-dir", default=None, help="手动指定 WorkBuddy 项目会话目录")
    args = ap.parse_args()
    apply_full_flag(args, has_injected=True)

    data_dir = Path(args.data_dir).expanduser() if args.data_dir else DEFAULT_DATA_DIR
    project_dir = Path(args.project_dir).expanduser() if args.project_dir else None
    if project_dir and not project_dir.is_dir():
        sys.exit(f"找不到指定会话目录：{project_dir}")
    if not project_dir and not data_dir.is_dir():
        sys.exit(f"找不到 WorkBuddy 数据目录：{data_dir}（可用 --data-dir 指定）")

    sessions = collect(
        workspace=args.workspace,
        all_workspaces=args.all,
        include_subfolders=args.include_subfolders,
        session_prefix=args.session,
        data_dir=data_dir,
        project_dir=project_dir,
        keep_system=args.system,
        include_subagents=args.subagents,
    )
    if not sessions:
        if args.session:
            sys.exit(f"未找到 ID 以 {args.session} 开头的 WorkBuddy 会话。")
        target, _, _ = target_path_variants(args.workspace)
        sys.exit(f"未找到匹配工作区 {target} 的 WorkBuddy 会话（可用 -w 指定工作区，或 --all 导出全部）。")

    if project_dir:
        scope_desc = f"`{project_dir}`"
    elif args.all:
        scope_desc = "全部项目"
    else:
        target, _, _ = target_path_variants(args.workspace)
        scope_desc = f"`{target}`"

    output_sessions("WorkBuddy", "wb", scope_desc, sessions, args)


if __name__ == "__main__":
    main()
