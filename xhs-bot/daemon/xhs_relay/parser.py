"""Xiaohongshu IM message parser, URL cleaner, reorder buffer, and WS frame decoder."""

from __future__ import annotations

import base64
import html
import json
import re
import urllib.parse
from typing import Any

from .models import ParsedMessage, PendingRow

XHSLINK_RE = re.compile(r"https?://xhslink\.(?:com|cn)/[A-Za-z0-9/_-]+")
NOTE_ID_RE = re.compile(r"/item/([0-9a-fA-F]{24})")


def build_clean_note_url(link: str, fallback_note_id: str = "") -> tuple[str, str, str, str]:
    """Return `(forwarded_url, note_id, xsec_token, xsec_source)`."""
    short = XHSLINK_RE.search(link)
    if short:
        return short.group(0), fallback_note_id, "", ""

    parsed = urllib.parse.urlparse(link)
    qs = urllib.parse.parse_qs(parsed.query)
    note_id = fallback_note_id
    if not note_id:
        m = NOTE_ID_RE.search(link)
        if m:
            note_id = m.group(1)
        else:
            segs = [s for s in parsed.path.split("/") if s]
            if segs:
                note_id = segs[-1]

    xsec_token = (qs.get("xsec_token") or [""])[0]
    xsec_source = (qs.get("xsec_source") or [""])[0]
    if not note_id:
        return "", "", xsec_token, xsec_source

    if parsed.query:
        full_query = urllib.parse.quote(parsed.query, safe="-_.~=&%+")
        url = f"https://www.xiaohongshu.com/explore/{note_id}?{full_query}"
    else:
        url = f"https://www.xiaohongshu.com/explore/{note_id}"
    return url, note_id, xsec_token, xsec_source


def resolve_link_label(title: str, *, desc: str = "", author: str = "") -> str:
    """Pick clean clickable link text for a Xiaohongshu note."""
    t = title.strip()
    if t:
        return t
    d = " ".join(desc.split())
    if d:
        return d[:57] + "..." if len(d) > 60 else d
    a = author.strip()
    if a:
        return f"{a} 的小红书笔记"
    return "小红书笔记"


def format_link_line(url: str, message_prefix: str) -> str:
    return f"{message_prefix} {url}" if message_prefix else url


def format_clickable_link_html(url: str, label: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}">{html.escape(label, quote=False)}</a>'


def format_share_comment_html(url: str, comment_text: str, message_prefix: str) -> str:
    head = html.escape(format_link_line(url, message_prefix), quote=False)
    quote = html.escape(comment_text.strip(), quote=False)
    return f"{head}\n\n<blockquote>{quote}</blockquote>"


def format_share_comment_clickable_html(url: str, label: str, comment_text: str) -> str:
    head = format_clickable_link_html(url, label)
    quote = html.escape(comment_text.strip(), quote=False)
    return f"{head}\n\n<blockquote>{quote}</blockquote>"


def parse_im_message(
    raw_msg: dict[str, Any],
    allowed_senders: frozenset[str],
    *,
    message_prefix: str = "",
    forward_non_note: bool = True,
) -> ParsedMessage | None:
    if raw_msg.get("revoked"):
        return None
    sender_id = str(raw_msg.get("sender_id") or "")
    if sender_id not in allowed_senders:
        return None
    msg_id = str(raw_msg.get("id") or "")
    if not msg_id:
        return None

    outer_raw = raw_msg.get("content")
    if not isinstance(outer_raw, str):
        return None
    try:
        outer = json.loads(outer_raw)
    except json.JSONDecodeError:
        return None

    content_type = int(outer.get("content_type", -1))
    inner_raw = outer.get("content")
    store_id = int(raw_msg.get("store_id") or 0)
    receiver_id = str(raw_msg.get("receiver_id") or "")
    created_at = int(raw_msg.get("created_at") or 0)
    raw_json = json.dumps(raw_msg, ensure_ascii=False)

    # 1. Shared note card OR shared comment on a note (content_type == 3)
    if content_type == 3 and isinstance(inner_raw, str):
        try:
            inner = json.loads(inner_raw)
        except json.JSONDecodeError:
            return None
        link = str(inner.get("link") or "")
        fallback_id = str(inner.get("id") or inner.get("noteId") or "")
        forwarded_url, note_id, xsec_token, xsec_source = build_clean_note_url(link, fallback_id)
        if not forwarded_url:
            return None

        inner_type = str(inner.get("type") or "")
        user_obj = inner.get("user") if isinstance(inner.get("user"), dict) else {}
        author = str(user_obj.get("nickname") or inner.get("nickname") or "")
        title = str(inner.get("title") or "")
        desc = str(inner.get("desc") or "")
        note_type = str(inner.get("noteType") or inner_type or "")
        link_label = resolve_link_label(title, desc=desc, author=author)

        comment_text = ""
        if inner_type == "shareComment" or inner.get("realCommentContent") or inner.get("commentContent"):
            comment_text = str(
                inner.get("realCommentContent") or inner.get("commentContent") or ""
            ).strip()

        if comment_text:
            send_text = format_share_comment_html(forwarded_url, comment_text, message_prefix)
            parse_mode = "HTML"
            edit_text = format_share_comment_clickable_html(
                forwarded_url, link_label, comment_text
            )
            edit_parse_mode = "HTML"
            msg_kind = "share_comment"
        else:
            send_text = format_link_line(forwarded_url, message_prefix)
            parse_mode = ""
            edit_text = format_clickable_link_html(forwarded_url, link_label)
            edit_parse_mode = "HTML"
            msg_kind = "note"

        return ParsedMessage(
            msg_id=msg_id,
            store_id=store_id,
            sender_id=sender_id,
            receiver_id=receiver_id,
            content_type=content_type,
            msg_kind=msg_kind,
            note_id=note_id,
            note_type=note_type,
            xsec_token=xsec_token,
            xsec_source=xsec_source,
            title=title,
            author=author,
            comment_text=comment_text,
            created_at=created_at,
            forwarded_url=forwarded_url,
            send_text=send_text,
            parse_mode=parse_mode,
            raw_json=raw_json,
            edit_text=edit_text,
            edit_parse_mode=edit_parse_mode,
        )

    # 2. Text messages (content_type == 1): short links or plain text / accompanying comments
    if content_type == 1 and isinstance(inner_raw, str):
        text = inner_raw.strip()
        if not text:
            return None
        m = XHSLINK_RE.search(text)
        if m:
            short_url = m.group(0)
            return ParsedMessage(
                msg_id=msg_id,
                store_id=store_id,
                sender_id=sender_id,
                receiver_id=receiver_id,
                content_type=content_type,
                msg_kind="shortlink",
                note_id="",
                note_type="shortlink",
                xsec_token="",
                xsec_source="",
                title="",
                author="",
                comment_text="",
                created_at=created_at,
                forwarded_url=short_url,
                send_text=format_link_line(short_url, message_prefix),
                parse_mode="",
                raw_json=raw_json,
            )
        if not forward_non_note:
            return None
        return ParsedMessage(
            msg_id=msg_id,
            store_id=store_id,
            sender_id=sender_id,
            receiver_id=receiver_id,
            content_type=content_type,
            msg_kind="text",
            note_id="",
            note_type="text",
            xsec_token="",
            xsec_source="",
            title="",
            author="",
            comment_text="",
            created_at=created_at,
            forwarded_url="",
            send_text=text,
            parse_mode="",
            raw_json=raw_json,
        )

    # 3. Other user-sent non-note messages (skip content_type == 0 system notices)
    if content_type > 0 and forward_non_note:
        fallback_text = str(outer.get("front_chain") or "").strip()
        if fallback_text:
            return ParsedMessage(
                msg_id=msg_id,
                store_id=store_id,
                sender_id=sender_id,
                receiver_id=receiver_id,
                content_type=content_type,
                msg_kind="other",
                note_id="",
                note_type=f"type_{content_type}",
                xsec_token="",
                xsec_source="",
                title="",
                author="",
                comment_text="",
                created_at=created_at,
                forwarded_url="",
                send_text=fallback_text,
                parse_mode="",
                raw_json=raw_json,
            )

    return None


def reorder_pending_rows(rows: list[PendingRow], cluster_window_ms: int = 2000) -> list[PendingRow]:
    """Ensure note cards are sent BEFORE accompanying user comments sent in the same share action."""
    if len(rows) <= 1:
        return rows
    ordered = sorted(rows, key=lambda r: (r.created_at, r.store_id))
    result: list[PendingRow] = []
    cluster: list[PendingRow] = [ordered[0]]

    def _flush_cluster(buf: list[PendingRow]) -> None:
        buf.sort(key=lambda r: 0 if r.msg_kind in ("note", "share_comment", "shortlink") else 1)
        result.extend(buf)

    for row in ordered[1:]:
        if row.created_at - cluster[-1].created_at <= cluster_window_ms:
            cluster.append(row)
        else:
            _flush_cluster(cluster)
            cluster = [row]
    _flush_cluster(cluster)
    return result


def _extract_pb_json_objects(raw: bytes) -> list[dict[str, Any]]:
    """Walk top-level protobuf fields and return any length-delimited JSON objects."""
    objs: list[dict[str, Any]] = []
    pos = 0
    n = len(raw)

    def read_varint() -> int:
        nonlocal pos
        val = 0
        shift = 0
        while pos < n:
            b = raw[pos]
            pos += 1
            val |= (b & 0x7F) << shift
            if not (b & 0x80):
                return val
            shift += 7
        raise ValueError("truncated varint")

    try:
        while pos < n:
            tag = read_varint()
            wire_type = tag & 0x07
            if wire_type == 0:
                read_varint()
            elif wire_type == 1:
                pos += 8
            elif wire_type == 2:
                length = read_varint()
                chunk = raw[pos : pos + length]
                pos += length
                if chunk.startswith(b"{") and chunk.endswith(b"}"):
                    try:
                        parsed = json.loads(chunk.decode("utf-8"))
                        if isinstance(parsed, dict):
                            objs.append(parsed)
                    except Exception:
                        pass
            elif wire_type == 5:
                pos += 4
            else:
                break
    except Exception:
        pass

    # Fallback: scan for embedded JSON starting with {"content":
    if not objs:
        idx = raw.find(b'{"content":')
        if idx != -1:
            try:
                parsed = json.loads(raw[idx:].decode("utf-8"))
                if isinstance(parsed, dict):
                    objs.append(parsed)
            except Exception:
                pass
    return objs


def decode_rwp_ws_frame(payload_data: str) -> tuple[str, list[dict[str, Any]]]:
    """Decode an `apppush-rws.xiaohongshu.com/rwp` WebSocket text frame.

    Returns `(biz, normalized_im_messages)`.
    """
    if not payload_data or not payload_data.startswith("{"):
        return "", []
    try:
        frame = json.loads(payload_data)
    except json.JSONDecodeError:
        return "", []
    if frame.get("t") != 4:
        return "", []

    d_obj = (frame.get("b") or {}).get("d") or {}
    biz = str(d_obj.get("biz") or "")
    if biz != "im":
        return biz, []

    messages: list[dict[str, Any]] = []
    for item in d_obj.get("b") or []:
        b64_data = item.get("d")
        if not isinstance(b64_data, str):
            continue
        try:
            raw_bytes = base64.b64decode(b64_data)
        except Exception:
            continue
        for obj in _extract_pb_json_objects(raw_bytes):
            if "content" not in obj or "sender" not in obj:
                continue
            messages.append(
                {
                    "id": str(obj.get("message_id") or item.get("m") or ""),
                    "sender_id": str(obj.get("sender") or ""),
                    "receiver_id": str(obj.get("receiver") or ""),
                    "created_at": int(obj.get("timestamp") or 0),
                    "store_id": int(obj.get("store_id") or 0),
                    "uuid": str(obj.get("uuid") or ""),
                    "revoked": bool(obj.get("revoked", False)),
                    "group_chat": bool(obj.get("group_chat", False)),
                    "domain": str(obj.get("domain") or "red"),
                    "content": obj.get("content"),
                }
            )
    return "im", messages
