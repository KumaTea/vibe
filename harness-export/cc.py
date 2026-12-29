#!/usr/bin/env python3
"""导出 Claude Code CLI 会话历史到可读 Markdown（纯标准库，兼容 Windows / Linux / macOS）。

数据来源：
1. ~/.claude/projects/<project>/<session>.jsonl（完整记录，含回复、思考、工具调用）
2. ~/.claude/history.jsonl（仅用户提示词，作为已清理旧记录的兜底，可用 --no-history 关闭）

用法示例:
    python cc.py                       # 当前目录 → cc-export.md
    python cc.py --split               # 按会话拆分到 cc-export/ + INDEX.md
    python cc.py --list                # 只列出会话
    python cc.py -u                    # 只导用户消息
    python cc.py --full                # 附带思考、工具调用与系统标签
    python cc.py --all                 # 导出全部项目
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from _claude import CLAUDE_DIR, clean_prompt, parse_transcript_files, project_dir_cwd
from _common import (
    Event,
    Session,
    apply_full_flag,
    build_parser,
    clean_argv,
    matches_workspace,
    output_sessions,
    parse_ts,
    read_jsonl,
    target_path_variants,
)

_PASTE_REF_RE = re.compile(r"\[Pasted text #(\d+)(?: \+\d+ lines)?\]")


def _encode_claude_project(path: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def _find_project_dirs(
    claude_dir: Path,
    workspace: str | Path | None,
    all_workspaces: bool,
    include_subfolders: bool,
) -> list[Path]:
    root = claude_dir / "projects"
    if not root.is_dir():
        return []
    if all_workspaces:
        return [d for d in sorted(root.iterdir()) if d.is_dir()]

    _, targets, raw_variants = target_path_variants(workspace)
    encoded_set = {_encode_claude_project(r) for r in raw_variants}
    encoded_cmp = {e.lower() for e in encoded_set} if os.name == "nt" else encoded_set

    found: list[Path] = []
    for d in sorted(root.iterdir()):
        if not d.is_dir():
            continue
        dname = d.name.lower() if os.name == "nt" else d.name
        if dname in encoded_cmp or any(len(e) > 200 and dname.startswith(e[:200]) for e in encoded_cmp):
            found.append(d)
            continue
        dcwd = project_dir_cwd(d)
        if dcwd and matches_workspace(dcwd, targets, include_subfolders=include_subfolders):
            found.append(d)
    return found


def _load_transcripts(
    dirs: list[Path],
    *,
    session_prefix: str | None,
    keep_system: bool,
    skip_ids: set[str],
) -> tuple[list[Session], set[str]]:
    raw_sessions: list[tuple[Session, list[str]]] = []
    seen_ids: set[str] = set()

    for d in dirs:
        for path in sorted(d.glob("*.jsonl")):
            sid = path.stem
            seen_ids.add(sid)
            if sid in skip_ids:
                continue
            if session_prefix and not sid.startswith(session_prefix):
                continue
            events, meta = parse_transcript_files([path], keep_system=keep_system, drop_housekeeping=True)
            if not events:
                continue
            s = Session(
                id=sid,
                title=meta["title"],
                original_title=meta["original_title"],
                created=meta["created"],
                updated=meta["updated"],
                workspaces=meta["cwds"],
                model=meta["model"],
                events=events,
                source="Claude Code",
            )
            raw_sessions.append((s, meta["prompt_uuids"]))

    # Deduplicate forked/continued sessions: original ends first and keeps shared prompts.
    raw_sessions.sort(key=lambda pair: (
        pair[0].created or parse_ts(0),
        pair[0].updated or parse_ts(0),
        pair[0].id,
    ))
    claimed_uuids: set[str] = set()
    sessions: list[Session] = []
    for s, _ in raw_sessions:
        filtered: list[Event] = []
        skip_until_new_user = False
        for ev in s.events:
            if ev.kind == "user":
                if ev.meta and ev.meta in claimed_uuids:
                    skip_until_new_user = True
                    continue
                if ev.meta:
                    claimed_uuids.add(ev.meta)
                skip_until_new_user = False
                filtered.append(ev)
            elif not skip_until_new_user:
                filtered.append(ev)
        if any(e.kind == "user" for e in filtered):
            s.events = filtered
            sessions.append(s)
    return sessions, seen_ids


def _load_history_fallback(
    claude_dir: Path,
    *,
    workspace: str | Path | None,
    all_workspaces: bool,
    include_subfolders: bool,
    session_prefix: str | None,
    skip_ids: set[str],
    keep_system: bool,
) -> list[Session]:
    path = claude_dir / "history.jsonl"
    if not path.is_file():
        return []
    targets = set() if (all_workspaces or session_prefix) else target_path_variants(workspace)[1]

    grouped: dict[str, Session] = {}
    for rec in read_jsonl(path):
        proj = rec.get("project") or ""
        if not all_workspaces and not session_prefix:
            if not matches_workspace(proj, targets, include_subfolders=include_subfolders):
                continue
        sid = str(rec.get("sessionId") or "")
        if sid in skip_ids:
            continue
        if session_prefix and not sid.startswith(session_prefix):
            continue

        pastes = rec.get("pastedContents") or {}

        def _expand(m: re.Match[str]) -> str:
            paste = pastes.get(m[1]) or {}
            if paste.get("content") is not None:
                return str(paste["content"])
            cached = claude_dir / "paste-cache" / f"{paste.get('contentHash')}.txt"
            return cached.read_text(encoding="utf-8", errors="replace") if cached.is_file() else m[0]

        raw_txt = _PASTE_REF_RE.sub(_expand, rec.get("display") or "")
        text = clean_prompt(raw_txt, keep_system=keep_system, drop_housekeeping=True)
        if not text:
            continue
        ts = parse_ts(rec.get("timestamp"))
        if not sid:
            sid = f"history-{ts.strftime('%Y-%m-%d') if ts else 'unknown'}"
            if sid in skip_ids or (session_prefix and not sid.startswith(session_prefix)):
                continue

        sess = grouped.get(sid)
        if sess is None:
            sess = Session(
                id=sid,
                created=ts,
                updated=ts,
                workspaces=[proj] if proj else [],
                notes=["仅用户消息（来源 history.jsonl，原始记录已清理）"],
                source="Claude Code",
            )
            grouped[sid] = sess
        else:
            if ts:
                if not sess.created or ts < sess.created:
                    sess.created = ts
                if not sess.updated or ts > sess.updated:
                    sess.updated = ts
        sess.events.append(Event(kind="user", ts=ts, text=text))
    return list(grouped.values())


def collect(
    *,
    workspace: str | Path | None = None,
    all_workspaces: bool = False,
    include_subfolders: bool = False,
    session_prefix: str | None = None,
    data_dir: Path | None = None,
    keep_system: bool = False,
    include_history: bool = True,
    skip_ids: set[str] | None = None,
) -> list[Session]:
    claude_dir = data_dir or CLAUDE_DIR
    if not claude_dir.is_dir():
        return []
    skip = set(skip_ids or ())
    dirs = _find_project_dirs(
        claude_dir, workspace, all_workspaces or bool(session_prefix), include_subfolders
    )
    sessions, seen_ids = _load_transcripts(
        dirs, session_prefix=session_prefix, keep_system=keep_system, skip_ids=skip
    )
    if include_history:
        sessions.extend(_load_history_fallback(
            claude_dir,
            workspace=workspace,
            all_workspaces=all_workspaces,
            include_subfolders=include_subfolders,
            session_prefix=session_prefix,
            skip_ids=seen_ids | skip,
            keep_system=keep_system,
        ))
    return sessions


def main() -> None:
    clean_argv()
    ap = build_parser(
        "Claude Code", "cc",
        "导出 Claude Code CLI 会话历史（按会话创建时间排序）。",
        workspace_scoped=True, has_system=True, default_data_dir=CLAUDE_DIR,
    )
    ap.add_argument("--no-history", action="store_true", help="不从 history.jsonl 兜底已清理的旧会话")
    args = ap.parse_args()
    apply_full_flag(args, has_system=True)

    data_dir = Path(args.data_dir).expanduser() if args.data_dir else CLAUDE_DIR
    if not data_dir.is_dir():
        sys.exit(f"找不到 Claude Code 数据目录：{data_dir}（可用 --data-dir 指定）")

    sessions = collect(
        workspace=args.workspace,
        all_workspaces=args.all,
        include_subfolders=args.include_subfolders,
        session_prefix=args.session,
        data_dir=data_dir,
        keep_system=args.system,
        include_history=not args.no_history,
    )
    if not sessions:
        if args.session:
            sys.exit(f"未找到 ID 以 {args.session} 开头的 Claude Code 会话。")
        target, _, _ = target_path_variants(args.workspace)
        sys.exit(f"未找到匹配工作区 {target} 的 Claude Code 会话（可用 -w 指定工作区，或 --all 导出全部）。")

    if args.all:
        scope_desc = "全部项目"
    else:
        target, _, _ = target_path_variants(args.workspace)
        scope_desc = f"`{target}`"

    output_sessions("Claude Code", "cc", scope_desc, sessions, args)


if __name__ == "__main__":
    main()
