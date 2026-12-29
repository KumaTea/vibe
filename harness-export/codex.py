#!/usr/bin/env python3
"""导出 OpenAI Codex CLI / App 会话历史到可读 Markdown（纯标准库）。

直接读取 ~/.codex/sessions/YYYY/MM/DD/*.jsonl 与自动压缩后的 *.jsonl.zst，
并结合 session_index.jsonl 与 state_*.sqlite 提取当前标题与原始自动生成标题。

用法示例:
    python codex.py                    # 当前目录 → codex-export.md
    python codex.py --split            # 按会话拆分到 codex-export/ + INDEX.md
    python codex.py --list             # 只列出会话
    python codex.py -u                 # 只导用户消息
    python codex.py --full             # 附带思考摘要与工具调用/结果
    python codex.py --all              # 导出全部工作区
"""

from __future__ import annotations

import json
import sqlite3
import sys
from contextlib import closing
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
    target_path_variants,
)

DEFAULT_DATA_DIR = Path.home() / ".codex"

_INJECTED_USER_PREFIXES = (
    "# AGENTS.md instructions",
    "<environment_context>",
    "<permissions instructions>",
    "<external_codex_apps_open_page>",
    "<recommended_plugins>",
    "<turn_aborted>",
    "<INSTRUCTIONS>",
)


def _content_text(raw: Any) -> str:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        parts: list[str] = []
        for b in raw:
            if isinstance(b, dict):
                t = b.get("type")
                if t in ("input_text", "output_text", "text"):
                    parts.append(b.get("text") or "")
                elif t in ("input_image", "image"):
                    parts.append("[图片]")
                else:
                    parts.append(json.dumps(b, ensure_ascii=False))
            else:
                parts.append(str(b))
        return "\n".join(p for p in parts if p)
    if isinstance(raw, dict):
        return json.dumps(raw, ensure_ascii=False, indent=2)
    return str(raw or "")


def _is_injected_user(text: str) -> bool:
    s = text.lstrip()
    return any(s.startswith(p) for p in _INJECTED_USER_PREFIXES)


def _is_guardian_or_subagent(source: Any) -> tuple[bool, bool]:
    """Return (is_guardian, is_other_subagent) from session_meta.source."""
    if not isinstance(source, dict) or "subagent" not in source:
        return False, False
    sub = source.get("subagent")
    if isinstance(sub, dict) and sub.get("other") == "guardian":
        return True, False
    return False, True


def _load_title_history(data_dir: Path) -> dict[str, tuple[str, str]]:
    """Return {session_id: (current_title, original_title)} from session_index.jsonl & state_*.sqlite."""
    first_seen: dict[str, str] = {}
    latest: dict[str, str] = {}

    idx_path = data_dir / "session_index.jsonl"
    if idx_path.is_file():
        for rec in read_jsonl(idx_path):
            sid = str(rec.get("id") or "").strip()
            name = str(rec.get("thread_name") or "").strip()
            if sid and name:
                first_seen.setdefault(sid, name)
                latest[sid] = name

    dbs = sorted(
        (p for p in data_dir.glob("state_*.sqlite") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if dbs:
        try:
            conn = open_sqlite_ro(dbs[0], prefix="codexexport-")
            for sid, name in conn.execute("select id, name from threads where name is not null and name != ''"):
                sid_s = str(sid).strip()
                name_s = str(name).strip()
                if sid_s and name_s:
                    first_seen.setdefault(sid_s, name_s)
                    latest.setdefault(sid_s, name_s)
            conn.close()
        except sqlite3.Error:
            pass

    return {sid: (latest.get(sid, ""), first_seen.get(sid, "")) for sid in set(first_seen) | set(latest)}


def _strip_rollout_suffix(path: Path) -> str:
    name = path.name
    for ext in (".jsonl.zst", ".jsonl.gz", ".jsonl"):
        if name.lower().endswith(ext):
            return name[:-len(ext)]
    return path.stem


def _iter_rollout_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    files = [
        p for p in root.rglob("*")
        if p.is_file() and p.name.lower().endswith((".jsonl", ".jsonl.zst"))
    ]
    files.sort()
    return files


def _load_session(
    path: Path,
    titles: dict[str, tuple[str, str]],
    *,
    include_subagents: bool = False,
    allow_guardian: bool = False,
) -> Session | None:
    sid = _strip_rollout_suffix(path)
    seen_meta_id = False
    cwds: list[str] = []
    cwds_seen: set[str] = set()
    stamps: list = []
    call_names: dict[str, str] = {}
    event_msg_events: list[Event] = []
    resp_msg_events: list[Event] = []
    has_event_msgs = False
    model = ""
    forked_from = ""
    meta_source: Any = None

    for rec in read_jsonl(path):
        ts = parse_ts(rec.get("timestamp"))
        if ts:
            stamps.append(ts)
        rtype = rec.get("type")
        payload = rec.get("payload")
        if not isinstance(payload, dict):
            continue

        if rtype == "session_meta":
            meta_sid = payload.get("id") or payload.get("session_id")
            if meta_sid and not seen_meta_id:
                sid = str(meta_sid)
                seen_meta_id = True
            if meta_source is None and "source" in payload:
                meta_source = payload.get("source")
            if payload.get("cwd"):
                c = str(payload["cwd"])
                if c not in cwds_seen:
                    cwds_seen.add(c)
                    cwds.append(c)
            if payload.get("forked_from_id") and not forked_from:
                forked_from = str(payload["forked_from_id"])
            if payload.get("model"):
                model = str(payload["model"])

        elif rtype == "turn_context":
            if payload.get("cwd"):
                c = str(payload["cwd"])
                if c not in cwds_seen:
                    cwds_seen.add(c)
                    cwds.append(c)
            if payload.get("model"):
                model = str(payload["model"])

        elif rtype == "event_msg":
            ptype = payload.get("type")
            if ptype == "user_message":
                msg = (payload.get("message") or "").strip()
                if msg:
                    has_event_msgs = True
                    event_msg_events.append(Event(kind="user", ts=ts, text=msg))
            elif ptype == "agent_message":
                msg = (payload.get("message") or "").strip()
                if msg:
                    has_event_msgs = True
                    event_msg_events.append(Event(kind="assistant", ts=ts, text=msg, model=model))
            elif ptype == "thread_settings_applied":
                m = (payload.get("thread_settings") or {}).get("model")
                if m:
                    model = str(m)

        elif rtype == "response_item":
            ptype = payload.get("type")
            if ptype == "message":
                role = payload.get("role")
                txt = _content_text(payload.get("content")).strip()
                if role == "user" and txt and not _is_injected_user(txt):
                    resp_msg_events.append(Event(kind="user", ts=ts, text=txt))
                elif role == "assistant" and txt:
                    resp_msg_events.append(Event(kind="assistant", ts=ts, text=txt, model=model))
            elif ptype == "reasoning":
                parts: list[str] = []
                for s in payload.get("summary") or []:
                    if isinstance(s, dict) and s.get("text"):
                        parts.append(str(s["text"]))
                    elif isinstance(s, str):
                        parts.append(s)
                content = payload.get("content")
                if isinstance(content, list):
                    for b in content:
                        if isinstance(b, dict) and b.get("text"):
                            parts.append(str(b["text"]))
                elif isinstance(content, str) and content.strip():
                    parts.append(content)
                txt = "\n".join(p.strip() for p in parts if p and p.strip())
                if txt:
                    ev = Event(kind="thinking", ts=ts, text=txt)
                    event_msg_events.append(ev)
                    resp_msg_events.append(ev)
            elif ptype in ("function_call", "custom_tool_call"):
                name = str(payload.get("name") or "?")
                cid = str(payload.get("call_id") or "")
                if cid:
                    call_names[cid] = name
                raw_args = payload.get("arguments") if ptype == "function_call" else payload.get("input")
                ev = Event(kind="tool_use", ts=ts, name=name, args=raw_args)
                event_msg_events.append(ev)
                resp_msg_events.append(ev)
            elif ptype in ("function_call_output", "custom_tool_call_output"):
                cid = str(payload.get("call_id") or "")
                name = call_names.get(cid) or "output"
                ev = Event(kind="tool_result", ts=ts, name=name, text=_content_text(payload.get("output")))
                event_msg_events.append(ev)
                resp_msg_events.append(ev)

    is_guardian, is_subagent = _is_guardian_or_subagent(meta_source)
    if is_guardian and not allow_guardian:
        return None
    if is_subagent and not include_subagents:
        return None

    events = event_msg_events if has_event_msgs else resp_msg_events
    if not events:
        return None

    try:
        mtime = parse_ts(path.stat().st_mtime)
    except OSError:
        mtime = None
    created = min(stamps) if stamps else mtime
    updated = max(stamps) if stamps else mtime

    cur_title, orig_title = titles.get(sid, ("", ""))
    notes = [f"forked from: `{forked_from[:12]}`"] if forked_from else []

    return Session(
        id=sid,
        title=cur_title,
        original_title=orig_title,
        created=created,
        updated=updated,
        workspaces=cwds,
        model=model,
        events=events,
        notes=notes,
        source="Codex",
    )


def _desktop_projects(root: Path) -> dict[str, list[str]]:
    """Desktop can move a chat before its next turn updates the rollout."""
    path = root / ".codex-global-state.sqlite"
    projects = {}
    if not path.is_file():
        return projects
    prefix = "thread-workspace-state-v1:"
    try:
        with closing(open_sqlite_ro(path, prefix="codexexport-")) as db:
            for key, raw in db.execute(
                "SELECT key, value FROM settings WHERE key GLOB ?", (prefix + "*",)
            ):
                try:
                    state = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                if not isinstance(state, dict):
                    continue
                for stage in ("pending", "applied"):
                    info = state.get(stage)
                    if not isinstance(info, dict):
                        continue
                    sources = info.get("projectSources")
                    if isinstance(sources, list):
                        paths = [p for p in sources if isinstance(p, str) and p.strip()]
                        if paths:
                            projects[key[len(prefix):]] = paths
                            break
    except (OSError, sqlite3.Error):
        pass
    return projects


def collect(
    *,
    workspace: str | Path | None = None,
    all_workspaces: bool = False,
    include_subfolders: bool = False,
    session_prefix: str | None = None,
    data_dir: Path | None = None,
    include_subagents: bool = False,
    include_archived: bool = False,
) -> list[Session]:
    root = data_dir or DEFAULT_DATA_DIR
    sess_root = root / "sessions"
    arch_root = root / "archived_sessions"
    if not sess_root.is_dir() and not (include_archived and arch_root.is_dir()):
        return []

    titles = _load_title_history(root)
    targets = set() if (all_workspaces or session_prefix) else target_path_variants(workspace)[1]

    projects = _desktop_projects(root)
    scan_roots: list[tuple[Path, bool]] = [(sess_root, False)]
    if include_archived and arch_root.is_dir():
        scan_roots.append((arch_root, True))

    latest: dict[str, tuple[tuple[float, float, int, int], Session]] = {}
    for scan_dir, is_archived in scan_roots:
        for p in _iter_rollout_files(scan_dir):
            s = _load_session(
                p, titles,
                include_subagents=include_subagents or bool(session_prefix),
                allow_guardian=bool(session_prefix),
            )
            if not s:
                continue
            if is_archived:
                s.notes.append("状态: archived")
            if session_prefix and not s.id.startswith(session_prefix):
                continue
            # Prefer latest recorded activity, then active over archived, then plain .jsonl over .zst.
            rank = (
                s.updated.timestamp() if s.updated else float("-inf"),
                s.created.timestamp() if s.created else float("-inf"),
                0 if is_archived else 1,
                1 if p.name.lower().endswith(".jsonl") else 0,
            )
            if s.id not in latest or rank >= latest[s.id][0]:
                latest[s.id] = (rank, s)

    sessions: list[Session] = []
    for _, s in latest.values():
        if s.id in projects:
            s.workspaces = projects[s.id]
        if not session_prefix and not all_workspaces:
            if not any(matches_workspace(w, targets, include_subfolders=include_subfolders) for w in s.workspaces):
                continue
        sessions.append(s)
    return sessions


def main() -> None:
    clean_argv()
    ap = build_parser(
        "Codex", "codex",
        "导出 Codex CLI / App 会话历史（按会话创建时间排序）。",
        workspace_scoped=True, default_data_dir=DEFAULT_DATA_DIR,
    )
    ap.add_argument("--subagents", action="store_true", help="包含子代理会话（仍默认跳过内部 Guardian 审核）")
    ap.add_argument("--include-archived", action="store_true", help="同时包含 ~/.codex/archived_sessions 中的已归档会话")
    args = ap.parse_args()
    apply_full_flag(args)

    data_dir = Path(args.data_dir).expanduser() if args.data_dir else DEFAULT_DATA_DIR
    if not (data_dir / "sessions").is_dir():
        sys.exit(f"找不到 Codex 会话目录：{data_dir / 'sessions'}（可用 --data-dir 指定）")

    sessions = collect(
        workspace=args.workspace,
        all_workspaces=args.all,
        include_subfolders=args.include_subfolders,
        session_prefix=args.session,
        data_dir=data_dir,
        include_subagents=args.subagents,
        include_archived=args.include_archived,
    )
    if not sessions:
        if args.session:
            sys.exit(f"未找到 ID 以 {args.session} 开头的 Codex 会话。")
        target, _, _ = target_path_variants(args.workspace)
        sys.exit(f"未找到匹配工作区 {target} 的 Codex 会话（可用 -w 指定工作区，或 --all 导出全部）。")

    if args.all:
        scope_desc = "全部工作区"
    else:
        target, _, _ = target_path_variants(args.workspace)
        scope_desc = f"`{target}`"

    output_sessions("Codex", "codex", scope_desc, sessions, args)


if __name__ == "__main__":
    main()
