"""Data models for parsed Xiaohongshu messages and pending relay rows."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ParsedMessage:
    msg_id: str
    store_id: int
    sender_id: str
    receiver_id: str
    content_type: int
    msg_kind: str  # note | share_comment | shortlink | text | other
    note_id: str
    note_type: str
    xsec_token: str
    xsec_source: str
    title: str
    author: str
    comment_text: str
    created_at: int
    forwarded_url: str
    send_text: str
    parse_mode: str  # "" or "HTML"
    raw_json: str
    edit_text: str = ""
    edit_parse_mode: str = ""


@dataclass
class PendingRow:
    msg_id: str
    store_id: int
    content_type: int
    msg_kind: str
    created_at: int
    forwarded_url: str
    send_text: str
    parse_mode: str
    edit_text: str = ""
    edit_parse_mode: str = ""
