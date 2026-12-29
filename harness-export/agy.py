#!/usr/bin/env python3
"""导出 Antigravity IDE 会话历史到可读 Markdown（纯标准库）。

数据来源（按优先级）：
1. brain/<conversation-id>/.system_generated/logs/transcript_full.jsonl（合并 chunks/）
2. conversation_summaries.db → conversations_fts_content（轨迹缺失时兜底）
3. conversation_summaries.db → conversation_summaries（标题、工作区、时间等元数据）

用法示例:
    python agy.py                      # 当前目录 → agy-export.md
    python agy.py --split              # 按会话拆分到 agy-export/ + INDEX.md
    python agy.py --list               # 只列出会话
    python agy.py -u                   # 只导用户消息
    python agy.py --full               # 附带思考、工具调用与系统消息
    python agy.py --all                # 导出全部工作区
"""

from __future__ import annotations

import html
import json
import re
import sqlite3
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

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


def default_data_dir() -> Path:
    base = Path.home() / ".gemini"
    for name in ("antigravity", "antigravity-cli"):
        cand = base / name
        if cand.is_dir():
            return cand
    return base / "antigravity"


DEFAULT_DATA_DIR = default_data_dir()

_USER_REQUEST_RE = re.compile(r"<USER_REQUEST>(.*?)</USER_REQUEST>", re.S | re.I)
_NOISE_BLOCK_RE = re.compile(
    r"<(ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|EPHEMERAL_MESSAGE)\b[^>]*>.*?</\1>",
    re.S | re.I,
)
_SYSTEM_MSG_RE = re.compile(r"^\s*The following is a <SYSTEM_MESSAGE>.*?attention to\.\s*", re.S | re.I)
_STAMP_LINE_RE = re.compile(r"^(Created|Completed) At: .*$", re.M)

_TOOL_HINT = (
    ("Command exited with code", "run_command"),
    ("Showing lines ", "read_file"),
    ("Encountered error in step execution", "error"),
)


def _decode_workspace_uri(uri: str) -> str:
    """file:///d%3A/path/to/proj -> D:/path/to/proj; file://fileserver/share/... -> //fileserver/share/..."""
    u = unquote(uri or "").strip()
    if u.lower().startswith("file://"):
        parsed = urlparse(u)
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            p = f"//{parsed.netloc}{parsed.path}"
        else:
            p = parsed.path or u[7:]
    else:
        p = u
    if re.match(r"^/[A-Za-z]:", p):
        p = p.lstrip("/")
    if len(p) > 1 and p[1] == ":":
        p = p[0].upper() + p[1:]
    return p


def _load_summaries(data_dir: Path) -> dict[str, dict]:
    db = data_dir / "conversation_summaries.db"
    if not db.is_file():
        return {}
    out: dict[str, dict] = {}
    try:
        conn = open_sqlite_ro(db, prefix="agyexport-")
        cols = [
            "conversation_id", "title", "preview", "step_count",
            "last_modified_time", "workspace_uris", "status", "last_user_input_time",
        ]
        for row in conn.execute(f"select {','.join(cols)} from conversation_summaries"):
            d = dict(zip(cols, row))
            try:
                uris = json.loads(d.get("workspace_uris") or "[]")
            except ValueError:
                uris = []
            d["workspaces"] = [w for w in (_decode_workspace_uri(u) for u in uris) if w]
            d["title"] = (d.get("title") or "").strip()
            d["preview"] = (d.get("preview") or "").strip()
            out[d["conversation_id"]] = d
        conn.close()
    except sqlite3.Error:
        pass
    return out


def _read_transcript(data_dir: Path, conv_id: str) -> list[dict]:
    logs = data_dir / "brain" / conv_id / ".system_generated" / "logs"
    if not logs.is_dir():
        return []
    merged: dict[tuple, dict] = {}
    sources = [logs / "transcript_full.jsonl"]
    chunk_dir = logs / "chunks" / "transcript_full"
    if chunk_dir.is_dir():
        sources.extend(sorted(chunk_dir.glob("*.jsonl")))
    for src in sources:
        for rec in read_jsonl(src):
            key = (rec.get("step_index"), rec.get("type"), rec.get("source"))
            if key not in merged:
                merged[key] = rec
    recs = list(merged.values())
    recs.sort(key=lambda r: (r.get("step_index") or 0))
    return recs


def _read_fts_bodies(conn: sqlite3.Connection, conv_id: str) -> list[dict]:
    try:
        rows = conn.execute(
            "select c1, c2, c13, c14 from conversations_fts_content where c0 = ? order by c1",
            (conv_id,),
        ).fetchall()
    except sqlite3.Error:
        return []
    out: list[dict] = []
    for chunk_index, first, user_body, agent_body in rows:
        if chunk_index is not None and chunk_index < 0:
            continue
        for body, kind in ((user_body, "USER_INPUT"), (agent_body, "PLANNER_RESPONSE")):
            if body and body.strip():
                out.append({"step_index": first or 0, "type": kind, "content": body, "_fallback": True})
    return out


def _clean_user(raw: str) -> str:
    if not raw:
        return ""
    body = _NOISE_BLOCK_RE.sub("", raw)
    hits = [html.unescape(m).strip() for m in _USER_REQUEST_RE.findall(body)]
    text = "\n\n".join(h for h in hits if h) if hits else html.unescape(body).strip()
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _clean_system(raw: str) -> str:
    text = _SYSTEM_MSG_RE.sub("", raw or "")
    text = text.replace("<SYSTEM_MESSAGE>", "").replace("</SYSTEM_MESSAGE>", "")
    return re.sub(r"\n{3,}", "\n\n", html.unescape(text)).strip()


def _clean_tool_output(raw: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", _STAMP_LINE_RE.sub("", raw or "")).strip()


def _tool_hint(content: str) -> str:
    head = content[:400]
    for prefix, name in _TOOL_HINT:
        if content.startswith(prefix) or f"\n{prefix}" in head:
            return name
    return ""


def _build_session(cid: str, meta: dict, records: list[dict]) -> Session:
    fallback = any(r.get("_fallback") for r in records)
    stamps = [parse_ts(r.get("created_at")) for r in records]
    stamps = [s for s in stamps if s]
    created = min(stamps) if stamps else parse_ts(meta.get("last_user_input_time"))
    updated = max(stamps) if stamps else parse_ts(meta.get("last_modified_time"))

    events: list[Event] = []
    pending: list[dict] = []

    for r in records:
        if r.get("_fallback"):
            kind = r.get("type")
            body = _clean_user(r.get("content") or "") if kind == "USER_INPUT" else (r.get("content") or "").strip()
            if body:
                events.append(Event(kind="user" if kind == "USER_INPUT" else "assistant", text=body))
            continue

        ts = parse_ts(r.get("created_at"))
        typ = r.get("type")

        if typ == "USER_INPUT":
            pending.clear()
            text = _clean_user(r.get("content") or "")
            if text:
                events.append(Event(kind="user", ts=ts, text=text))

        elif typ == "PLANNER_RESPONSE":
            think = (r.get("thinking") or "").strip()
            if think:
                events.append(Event(kind="thinking", ts=ts, text=think))
            text = (r.get("content") or "").strip()
            if text:
                events.append(Event(kind="assistant", ts=ts, text=text))
            calls = r.get("tool_calls") or []
            pending.extend(calls)
            for call in calls:
                name = str(call.get("name") or "?")
                cargs = call.get("args")
                summary = ""
                if isinstance(cargs, dict):
                    summary = str(cargs.get("toolSummary") or cargs.get("ToolSummary") or "")
                events.append(Event(kind="tool_use", ts=ts, name=name, args=cargs, meta=summary))

        elif typ == "GENERIC":
            raw_content = r.get("content") or ""
            body = _clean_tool_output(raw_content)
            err = r.get("error") or ""
            status = r.get("status") or ""
            name = (pending.pop(0).get("name") if pending else "") or _tool_hint(raw_content) or "输出"
            out_txt = f"error: {err}\n\n{body}".strip() if err else body
            events.append(Event(
                kind="tool_result", ts=ts, name=str(name), text=out_txt,
                meta="失败" if (status == "ERROR" or err) else "",
            ))

        elif typ == "SYSTEM_MESSAGE":
            body = _clean_system(r.get("content") or "")
            if body:
                events.append(Event(kind="system", ts=ts, text=body))

    title = meta.get("title") or ""
    preview = meta.get("preview") or ""
    notes: list[str] = []
    if fallback:
        notes.append("⚠ 该会话的 brain 轨迹缺失，正文取自全文索引分块，可能不完整")

    return Session(
        id=cid,
        title=title or preview,
        original_title=preview,
        created=created,
        updated=updated,
        workspaces=list(meta.get("workspaces") or []),
        events=events,
        notes=notes,
        source="Antigravity",
    )


def collect(
    *,
    workspace: str | Path | None = None,
    all_workspaces: bool = False,
    include_subfolders: bool = False,
    session_prefix: str | None = None,
    data_dir: Path | None = None,
) -> list[Session]:
    root = data_dir or DEFAULT_DATA_DIR
    if not root.is_dir():
        return []

    summaries = _load_summaries(root)
    ids = sorted(summaries) or sorted(p.stem for p in (root / "conversations").glob("*.db"))

    if session_prefix:
        picked = [i for i in ids if i.startswith(session_prefix)]
    elif all_workspaces:
        picked = ids
    else:
        _, targets, _ = target_path_variants(workspace)
        picked = [
            i for i in ids
            if any(
                matches_workspace(w, targets, include_subfolders=include_subfolders)
                for w in (summaries.get(i, {}).get("workspaces") or [])
            )
        ]

    if not picked:
        return []

    sessions: list[Session] = []
    fts_conn: sqlite3.Connection | None = None
    for cid in picked:
        records = _read_transcript(root, cid)
        if not records:
            if fts_conn is None:
                db = root / "conversation_summaries.db"
                fts_conn = open_sqlite_ro(db, prefix="agyexport-") if db.is_file() else None
            if fts_conn is not None:
                records = _read_fts_bodies(fts_conn, cid)
        if not records:
            continue
        s = _build_session(cid, summaries.get(cid, {}), records)
        if s.events:
            sessions.append(s)
    if fts_conn is not None:
        fts_conn.close()
    return sessions


def main() -> None:
    clean_argv()
    ap = build_parser(
        "Antigravity", "agy",
        "导出 Antigravity 会话历史（按会话创建时间排序）。",
        workspace_scoped=True, has_system=True, default_data_dir=DEFAULT_DATA_DIR,
    )
    args = ap.parse_args()
    apply_full_flag(args, has_system=True)

    data_dir = Path(args.data_dir).expanduser() if args.data_dir else DEFAULT_DATA_DIR
    if not data_dir.is_dir():
        sys.exit(f"找不到 Antigravity 数据目录：{data_dir}（可用 --data-dir 指定）")

    sessions = collect(
        workspace=args.workspace,
        all_workspaces=args.all,
        include_subfolders=args.include_subfolders,
        session_prefix=args.session,
        data_dir=data_dir,
    )
    if not sessions:
        if args.session:
            sys.exit(f"未找到 ID 以 {args.session} 开头的 Antigravity 会话。")
        target, _, _ = target_path_variants(args.workspace)
        sys.exit(f"未找到匹配工作区 {target} 的 Antigravity 会话（可用 -w 指定工作区，或 --all 导出全部）。")

    if args.all:
        scope_desc = "全部工作区"
    else:
        target, _, _ = target_path_variants(args.workspace)
        scope_desc = f"`{target}`"

    output_sessions("Antigravity", "agy", scope_desc, sessions, args)


if __name__ == "__main__":
    main()
