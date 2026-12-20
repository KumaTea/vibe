"""Telegram HTTP client with retry and per-category alert cooldowns."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.error
import urllib.request
from typing import Any

from .config import Config

log = logging.getLogger("xhs-relay")


def tg_send_message_sync(
    bot_token: str,
    chat_id: str,
    text: str,
    topic_id: int | None = None,
    disable_preview: bool = True,
    parse_mode: str = "",
) -> int | None:
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
    }
    if topic_id is not None:
        payload["message_thread_id"] = topic_id
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if disable_preview:
        payload["disable_web_page_preview"] = True
        payload["link_preview_options"] = {"is_disabled": True}

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Connection": "close"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data}")
        result = data.get("result") or {}
        return result.get("message_id")


def tg_edit_message_sync(
    bot_token: str,
    chat_id: str,
    message_id: int,
    text: str,
    disable_preview: bool = True,
    parse_mode: str = "",
) -> bool:
    url = f"https://api.telegram.org/bot{bot_token}/editMessageText"
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if disable_preview:
        payload["disable_web_page_preview"] = True
        payload["link_preview_options"] = {"is_disabled": True}

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Connection": "close"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if not data.get("ok"):
                raise RuntimeError(f"Telegram API error: {data}")
            return True
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        if exc.code == 400 and "message is not modified" in err_body.lower():
            return True
        raise RuntimeError(f"Telegram API editMessageText HTTP {exc.code}: {err_body}") from exc


class TelegramNotifier:
    """Handles forwarding messages to the main group and sending throttled alerts."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._last_alert_by_key: dict[str, float] = {}
        self._active_alerts: set[str] = set()

    async def send_message(
        self,
        text: str,
        *,
        chat_id: str | None = None,
        parse_mode: str = "",
        is_alert: bool = False,
    ) -> int | None:
        target_chat = chat_id or self.cfg.tg_chat_id
        topic_id = None if is_alert and target_chat != self.cfg.tg_chat_id else self.cfg.tg_topic_id
        if self.cfg.dry_run:
            log.info(
                "[DRY_RUN] sendMessage chat_id=%s parse_mode=%s text=%r",
                target_chat,
                parse_mode or "plain",
                text,
            )
            return 0
        last_exc: Exception | None = None
        for attempt in range(1, 4):
            try:
                return await asyncio.to_thread(
                    tg_send_message_sync,
                    self.cfg.tg_bot_token,
                    target_chat,
                    text,
                    topic_id,
                    True,
                    parse_mode,
                )
            except Exception as exc:
                last_exc = exc
                log.warning(
                    "Telegram API sendMessage failed (attempt %d/3, chat_id=%s): %s",
                    attempt,
                    target_chat,
                    exc,
                )
                if attempt < 3:
                    await asyncio.sleep(attempt * 3)
        assert last_exc is not None
        raise last_exc

    async def edit_message(
        self,
        message_id: int,
        text: str,
        *,
        chat_id: str | None = None,
        parse_mode: str = "",
    ) -> bool:
        target_chat = chat_id or self.cfg.tg_chat_id
        if self.cfg.dry_run:
            log.info(
                "[DRY_RUN] editMessageText chat_id=%s message_id=%s parse_mode=%s text=%r",
                target_chat,
                message_id,
                parse_mode or "plain",
                text,
            )
            return True
        last_exc: Exception | None = None
        for attempt in range(1, 4):
            try:
                return await asyncio.to_thread(
                    tg_edit_message_sync,
                    self.cfg.tg_bot_token,
                    target_chat,
                    message_id,
                    text,
                    True,
                    parse_mode,
                )
            except Exception as exc:
                last_exc = exc
                log.warning(
                    "Telegram API editMessageText failed (attempt %d/3, chat_id=%s, message_id=%s): %s",
                    attempt,
                    target_chat,
                    message_id,
                    exc,
                )
                if attempt < 3:
                    await asyncio.sleep(attempt * 2)
        assert last_exc is not None
        raise last_exc

    async def send_alert(
        self,
        category: str,
        text: str,
        *,
        cooldown_sec: int | None = None,
    ) -> bool:
        """Send an alert to `TG_ALERT_CHAT_ID` with per-category cooldown."""
        cd = self.cfg.alert_cooldown_sec if cooldown_sec is None else cooldown_sec
        now = time.monotonic()
        last = self._last_alert_by_key.get(category)
        if last is not None and (now - last) < cd:
            log.debug("Alert category=%s suppressed by cooldown (%ds)", category, cd)
            return False
        self._last_alert_by_key[category] = now
        self._active_alerts.add(category)
        try:
            await self.send_message(text, chat_id=self.cfg.tg_alert_chat_id, is_alert=True)
            log.info("Sent alert [%s] to chat_id=%s", category, self.cfg.tg_alert_chat_id)
            return True
        except Exception as exc:
            log.error("Failed to send Telegram alert [%s]: %s", category, exc)
            return False

    async def send_recovery(self, category: str, text: str) -> None:
        """Send a recovery notice only if an alert for `category` was previously sent."""
        if category not in self._active_alerts:
            return
        self._active_alerts.discard(category)
        self._last_alert_by_key.pop(category, None)
        try:
            await self.send_message(text, chat_id=self.cfg.tg_alert_chat_id, is_alert=True)
            log.info("Sent recovery notice [%s] to chat_id=%s", category, self.cfg.tg_alert_chat_id)
        except Exception as exc:
            log.warning("Failed to send recovery notice [%s]: %s", category, exc)

    def send_crash_alert_sync(self, text: str) -> None:
        """Best-effort synchronous alert used in fatal top-level crash handlers."""
        if self.cfg.dry_run:
            log.info("[DRY_RUN] crash alert: %s", text)
            return
        try:
            tg_send_message_sync(
                self.cfg.tg_bot_token,
                self.cfg.tg_alert_chat_id,
                text,
                topic_id=None,
                disable_preview=True,
            )
        except Exception as exc:
            log.error("Failed to send fatal crash alert: %s", exc)
