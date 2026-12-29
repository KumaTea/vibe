"""Shared Claude Code JSONL transcript parsing (used by cc.py and cc_desktop.py)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from _common import Event, parse_ts, read_jsonl

CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")

SYSTEM_TAGS = (
    "<local-command-", "<bash-input>", "<bash-stdout>", "<bash-stderr>",
    "<task-notification>", "<user-memory-input>", "<system-reminder>",
)

HOUSEKEEPING_COMMANDS = {
    "add-dir", "agents", "artifacts", "autocompact", "background", "bg", "bashes", "clear",
    "compact", "config", "context", "cost", "doctor", "effort", "exit", "export", "fast",
    "help", "hooks", "ide", "login", "logout", "mcp", "memory", "model", "output-style",
    "permissions", "plugin", "plugins", "privacy-settings", "quit", "release-notes",
    "rename", "resume", "rewind", "sandbox", "status", "statusline", "stop", "tasks",
    "terminal-setup", "theme", "todos", "upgrade", "usage", "vim",
}

_SYS_REMINDER_RE = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
_PASTED_TAG_RE = re.compile(r"\n{0,2}<pasted_content[^>]*>\n?|\n?</pasted_content[^>]*>\n{0,2}")
_CMD_NAME_RE = re.compile(r"<command-name>/?(.*?)</command-name>")
_CMD_ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.S)
_SLASH_RE = re.compile(r"/([\w:-]+)(\s|$)")


def clean_prompt(text: str, *, keep_system: bool = False, drop_housekeeping: bool = True) -> str | None:
    if not keep_system:
        text = _SYS_REMINDER_RE.sub("", text)
    text = _PASTED_TAG_RE.sub("", text).strip()
    if not text or text.startswith("[Request interrupted by user"):
        return None
    if not keep_system and text.startswith(SYSTEM_TAGS):
        return None
    cmd = _CMD_NAME_RE.search(text)
    if cmd:
        args = _CMD_ARGS_RE.search(text)
        text = f"/{cmd[1]} {args[1] if args else ''}".strip()
    if drop_housekeeping:
        slash = _SLASH_RE.match(text)
        if slash and slash[1] in HOUSEKEEPING_COMMANDS:
            return None
    return text


def content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for b in content or []:
        if isinstance(b, dict):
            t = b.get("type")
            if t == "text":
                parts.append(b.get("text", ""))
            elif t == "image":
                parts.append("[图片]")
    return "\n\n".join(p for p in parts if p)


def tool_result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return content_text(content) or json.dumps(content, ensure_ascii=False, indent=2)


def parse_transcript_files(
    paths: list[Path],
    *,
    keep_system: bool = False,
    drop_housekeeping: bool = True,
) -> tuple[list[Event], dict[str, Any]]:
    """Parse one or more Claude Code JSONL transcripts into (events, metadata)."""
    events: list[Event] = []
    seen_uuids: set[str] = set()
    titles: dict[str, str] = {}
    stamps: list = []
    cwds: list[str] = []
    cwds_seen: set[str] = set()
    call_names: dict[str, str] = {}
    prompt_uuids: list[str] = []
    model = ""

    for path in paths:
        for e in read_jsonl(path):
            kind = e.get("type")
            if kind in ("custom-title", "agent-name", "ai-title", "summary"):
                for field in ("customTitle", "agentName", "aiTitle", "summary"):
                    if e.get(field):
                        titles[field] = str(e[field]).strip()
            if e.get("cwd"):
                c = str(e["cwd"])
                if c not in cwds_seen:
                    cwds_seen.add(c)
                    cwds.append(c)

            uuid = e.get("uuid")
            if e.get("isSidechain") or (uuid and uuid in seen_uuids):
                continue
            if uuid:
                seen_uuids.add(uuid)

            ts = parse_ts(e.get("timestamp"))
            if ts:
                stamps.append(ts)

            msg = e.get("message") or {}
            raw = msg.get("content")

            if kind == "user":
                if e.get("isMeta") or e.get("isCompactSummary") or e.get("isVisibleInTranscriptOnly"):
                    continue
                if isinstance(raw, list) and any(
                    isinstance(b, dict) and b.get("type") == "tool_result" for b in raw
                ):
                    for b in raw:
                        if isinstance(b, dict) and b.get("type") == "tool_result":
                            cid = b.get("tool_use_id") or ""
                            events.append(Event(
                                kind="tool_result", ts=ts,
                                name=call_names.get(cid) or "tool",
                                text=tool_result_text(b.get("content")),
                            ))
                    continue
                if (e.get("origin") or {}).get("kind", "human") != "human":
                    continue
                text = clean_prompt(
                    content_text(raw), keep_system=keep_system, drop_housekeeping=drop_housekeeping
                )
                if text:
                    events.append(Event(kind="user", ts=ts, text=text, meta=uuid or ""))
                    if uuid:
                        prompt_uuids.append(uuid)

            elif kind == "attachment":
                att = e.get("attachment") or {}
                if (
                    att.get("type") == "queued_command"
                    and att.get("commandMode", "prompt") == "prompt"
                    and (att.get("origin") or {}).get("kind", "human") == "human"
                ):
                    raw_p = att.get("prompt")
                    text = clean_prompt(
                        raw_p if isinstance(raw_p, str) else content_text(raw_p),
                        keep_system=keep_system,
                        drop_housekeeping=drop_housekeeping,
                    )
                    if text:
                        key = att.get("source_uuid") or uuid or ""
                        events.append(Event(
                            kind="user",
                            ts=parse_ts(att.get("timestamp")) or ts,
                            text=text,
                            meta=key,
                        ))
                        if key:
                            prompt_uuids.append(key)

            elif kind == "assistant":
                if msg.get("model") == "<synthetic>" or e.get("isApiErrorMessage"):
                    continue
                m = str(msg.get("model") or "")
                if m:
                    model = m
                for b in raw if isinstance(raw, list) else []:
                    if not isinstance(b, dict):
                        continue
                    bt = b.get("type")
                    if bt == "text" and (b.get("text") or "").strip():
                        events.append(Event(kind="assistant", ts=ts, text=b["text"].strip(), model=m))
                    elif bt == "thinking" and (b.get("thinking") or "").strip():
                        events.append(Event(kind="thinking", ts=ts, text=b["thinking"].strip()))
                    elif bt == "tool_use":
                        name = str(b.get("name") or "?")
                        cid = b.get("id") or ""
                        if cid:
                            call_names[cid] = name
                        events.append(Event(kind="tool_use", ts=ts, name=name, args=b.get("input")))

    title = next(
        (titles[f] for f in ("customTitle", "agentName", "aiTitle", "summary") if f in titles),
        "",
    )
    original_title = titles.get("aiTitle") or titles.get("summary") or ""
    meta = {
        "title": title,
        "original_title": original_title,
        "created": min(stamps) if stamps else None,
        "updated": max(stamps) if stamps else None,
        "cwds": cwds,
        "model": model,
        "prompt_uuids": prompt_uuids,
    }
    return events, meta


def project_dir_cwd(d: Path) -> str:
    """Read the first recorded cwd from up to 3 JSONL files in a Claude project dir."""
    for f in sorted(d.glob("*.jsonl"))[:3]:
        for i, rec in enumerate(read_jsonl(f)):
            if i > 40:
                break
            if rec.get("cwd"):
                return str(rec["cwd"])
    return ""
