"""Runtime configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    cdp_host: str
    cdp_port: int
    allowed_sender_ids: frozenset[str]
    target_chat_url: str
    tg_bot_token: str
    tg_chat_id: str
    tg_alert_chat_id: str
    tg_topic_id: int | None
    message_prefix: str
    forward_non_note: bool
    db_path: Path
    novnc_url: str
    poll_min_sec: int
    poll_max_sec: int
    flush_delay_sec: float
    edit_delay_sec: float
    cluster_window_ms: int
    min_reload_gap_sec: float
    alert_cooldown_sec: int
    ws_capture_path: Path | None
    dry_run: bool

    @classmethod
    def from_env(cls) -> Config:
        senders_raw = os.environ["ALLOWED_SENDER_ID"]
        senders = frozenset(s.strip() for s in senders_raw.split(",") if s.strip())
        if not senders:
            raise ValueError("ALLOWED_SENDER_ID must not be empty")
        primary_sender = next(iter(senders))
        tg_chat_id = os.environ["TG_CHAT_ID"].strip()
        topic_raw = os.getenv("TG_TOPIC_ID", "").strip()
        return cls(
            cdp_host=os.getenv("CDP_HOST", "127.0.0.1"),
            cdp_port=int(os.getenv("CDP_PORT", "9222")),
            allowed_sender_ids=senders,
            target_chat_url=os.getenv(
                "TARGET_CHAT_URL",
                f"https://www.xiaohongshu.com/chat/{primary_sender}",
            ),
            tg_bot_token=os.environ["TG_BOT_TOKEN"].strip(),
            tg_chat_id=tg_chat_id,
            tg_alert_chat_id=os.getenv("TG_ALERT_CHAT_ID", tg_chat_id).strip() or tg_chat_id,
            tg_topic_id=int(topic_raw) if topic_raw else None,
            message_prefix=os.getenv("MESSAGE_PREFIX", "").strip(),
            forward_non_note=os.getenv("FORWARD_NON_NOTE", "true").lower() in ("1", "true", "yes"),
            db_path=Path(os.getenv("DB_PATH", "/var/lib/xhs-bot/messages.db")),
            novnc_url=os.getenv("NOVNC_URL", "http://127.0.0.1:6080/"),
            poll_min_sec=int(os.getenv("POLL_MIN_SEC", "7200")),
            poll_max_sec=int(os.getenv("POLL_MAX_SEC", "14400")),
            flush_delay_sec=float(os.getenv("FLUSH_DELAY_SEC", "1.5")),
            edit_delay_sec=float(os.getenv("EDIT_DELAY_SEC", "1.0")),
            cluster_window_ms=int(os.getenv("CLUSTER_WINDOW_MS", "2000")),
            min_reload_gap_sec=float(os.getenv("MIN_RELOAD_GAP_SEC", "30.0")),
            alert_cooldown_sec=int(os.getenv("ALERT_COOLDOWN_SEC", "21600")),
            ws_capture_path=Path(p) if (p := os.getenv("WS_CAPTURE_PATH", "").strip()) else None,
            dry_run=os.getenv("DRY_RUN", "false").lower() in ("1", "true", "yes"),
        )
