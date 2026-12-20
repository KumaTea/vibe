"""SQLite WAL persistence and deduplication for forwarded Xiaohongshu messages."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from .models import ParsedMessage, PendingRow


class MessageStore:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path))
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                msg_id TEXT PRIMARY KEY,
                store_id INTEGER,
                sender_id TEXT NOT NULL,
                receiver_id TEXT,
                content_type INTEGER NOT NULL,
                msg_kind TEXT DEFAULT 'note',
                note_id TEXT,
                note_type TEXT,
                xsec_token TEXT,
                xsec_source TEXT,
                title TEXT,
                author TEXT,
                comment_text TEXT DEFAULT '',
                created_at INTEGER,
                forwarded_url TEXT NOT NULL,
                send_text TEXT DEFAULT '',
                parse_mode TEXT DEFAULT '',
                edit_text TEXT DEFAULT '',
                edit_parse_mode TEXT DEFAULT '',
                raw_json TEXT NOT NULL,
                first_seen_at INTEGER NOT NULL,
                tg_sent_at INTEGER,
                tg_message_id INTEGER
            )
            """
        )
        # Backward-compatible migration for existing DBs
        existing_cols = {
            row[1] for row in self.conn.execute("PRAGMA table_info(messages)").fetchall()
        }
        migrations = [
            ("msg_kind", "TEXT DEFAULT 'note'"),
            ("comment_text", "TEXT DEFAULT ''"),
            ("send_text", "TEXT DEFAULT ''"),
            ("parse_mode", "TEXT DEFAULT ''"),
            ("edit_text", "TEXT DEFAULT ''"),
            ("edit_parse_mode", "TEXT DEFAULT ''"),
        ]
        for col, col_def in migrations:
            if col not in existing_cols:
                self.conn.execute(f"ALTER TABLE messages ADD COLUMN {col} {col_def}")
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_note_id ON messages(note_id)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_unsent ON messages(tg_sent_at) WHERE tg_sent_at IS NULL"
        )
        self.conn.commit()

    def upsert_if_new(self, msg: ParsedMessage, *, mark_already_sent: bool = False) -> bool:
        """Insert message if not seen before. Returns True if newly inserted."""
        now = int(time.time())
        tg_sent_at = now if mark_already_sent else None
        cur = self.conn.execute(
            """
            INSERT OR IGNORE INTO messages (
                msg_id, store_id, sender_id, receiver_id, content_type, msg_kind,
                note_id, note_type, xsec_token, xsec_source, title, author,
                comment_text, created_at, forwarded_url, send_text, parse_mode,
                edit_text, edit_parse_mode, raw_json, first_seen_at, tg_sent_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                msg.msg_id,
                msg.store_id,
                msg.sender_id,
                msg.receiver_id,
                msg.content_type,
                msg.msg_kind,
                msg.note_id,
                msg.note_type,
                msg.xsec_token,
                msg.xsec_source,
                msg.title,
                msg.author,
                msg.comment_text,
                msg.created_at,
                msg.forwarded_url,
                msg.send_text,
                msg.parse_mode,
                msg.edit_text,
                msg.edit_parse_mode,
                msg.raw_json,
                now,
                tg_sent_at,
            ),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def pending_messages(self) -> list[PendingRow]:
        cur = self.conn.execute(
            """
            SELECT msg_id, COALESCE(store_id, 0), content_type, COALESCE(msg_kind, 'note'),
                   COALESCE(created_at, 0), forwarded_url, COALESCE(send_text, ''), COALESCE(parse_mode, ''),
                   COALESCE(edit_text, ''), COALESCE(edit_parse_mode, '')
            FROM messages
            WHERE tg_sent_at IS NULL
            ORDER BY created_at ASC, store_id ASC, first_seen_at ASC
            """
        )
        return [PendingRow(*row) for row in cur.fetchall()]

    def mark_sent(self, msg_id: str, tg_message_id: int | None) -> None:
        self.conn.execute(
            "UPDATE messages SET tg_sent_at = ?, tg_message_id = ? WHERE msg_id = ?",
            (int(time.time()), tg_message_id, msg_id),
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
