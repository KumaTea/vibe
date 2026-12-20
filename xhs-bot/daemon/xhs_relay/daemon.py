"""Main passive CDP Xiaohongshu DM relay daemon."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import signal
import time
import traceback
from collections.abc import Awaitable, Callable
from typing import Any

import websockets

from .cdp import ensure_xhs_page_target
from .config import Config
from .parser import (
    decode_rwp_ws_frame,
    format_link_line,
    parse_im_message,
    reorder_pending_rows,
)
from .store import MessageStore
from .telegram import TelegramNotifier

log = logging.getLogger("xhs-relay")

RELOAD_QUIET_WINDOW_SEC = 15.0
CDP_ALERT_THRESHOLD = 5
FLUSH_ALERT_THRESHOLD = 2


class XhsRelayDaemon:
    def __init__(self, cfg: Config, store: MessageStore, notifier: TelegramNotifier) -> None:
        self.cfg = cfg
        self.store = store
        self.notifier = notifier
        self.stop_event = asyncio.Event()
        self.consecutive_errors = 0
        self.circuit_open = False
        self.last_health_ok_ts = 0.0
        self.last_reload_ts = 0.0
        self.cdp_fail_count = 0
        self.consecutive_flush_failures = 0
        self._flush_delay_task: asyncio.Task[None] | None = None
        self._flush_task: asyncio.Task[None] | None = None
        self._flush_lock = asyncio.Lock()
        self._edit_tasks: set[asyncio.Task[None]] = set()
        self._reload_cb: Callable[[str], Awaitable[None]] | None = None

    def schedule_compact_edit(
        self,
        *,
        tg_msg_id: int,
        msg_id: str,
        store_id: int,
        edit_text: str,
        edit_parse_mode: str,
    ) -> asyncio.Task[None]:
        async def _edit_after_delay() -> None:
            try:
                if self.cfg.edit_delay_sec > 0:
                    await asyncio.sleep(self.cfg.edit_delay_sec)
                await self.notifier.edit_message(
                    tg_msg_id,
                    edit_text,
                    parse_mode=edit_parse_mode,
                )
                log.info(
                    "Compacted store_id=%d msg_id=%s -> tg_msg_id=%s",
                    store_id,
                    msg_id,
                    tg_msg_id,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning(
                    "Failed to compact-edit store_id=%d msg_id=%s tg_msg_id=%s: %s",
                    store_id,
                    msg_id,
                    tg_msg_id,
                    exc,
                )

        task = asyncio.create_task(_edit_after_delay())
        self._edit_tasks.add(task)
        task.add_done_callback(self._edit_tasks.discard)
        return task

    def schedule_flush(self, delay_sec: float | None = None) -> None:
        if self.stop_event.is_set():
            return
        wait_s = self.cfg.flush_delay_sec if delay_sec is None else delay_sec
        if self._flush_delay_task and not self._flush_delay_task.done():
            self._flush_delay_task.cancel()

        async def _delayed() -> None:
            if wait_s > 0:
                await asyncio.sleep(wait_s)
            if self._flush_task and not self._flush_task.done():
                log.debug("Waiting for active Telegram flush before checking the queue again")
                # Rescheduling this delay must not cancel the Telegram send it waits for.
                await asyncio.shield(self._flush_task)
            self._flush_delay_task = None
            if not self.stop_event.is_set():
                self._flush_task = asyncio.current_task()
                await self.flush_pending()

        self._flush_delay_task = asyncio.create_task(_delayed())

    async def flush_pending(self) -> None:
        had_failure = False
        last_error = ""
        async with self._flush_lock:
            rows = reorder_pending_rows(
                self.store.pending_messages(),
                cluster_window_ms=self.cfg.cluster_window_ms,
            )
            for row in rows:
                if self.stop_event.is_set():
                    break
                text = row.send_text or format_link_line(row.forwarded_url, self.cfg.message_prefix)
                if not text:
                    self.store.mark_sent(row.msg_id, 0)
                    continue
                try:
                    tg_msg_id = await self.notifier.send_message(text, parse_mode=row.parse_mode)
                    self.store.mark_sent(row.msg_id, tg_msg_id)
                    self.consecutive_flush_failures = 0
                    log.info(
                        "Forwarded store_id=%d kind=%s msg_id=%s -> tg_msg_id=%s text=%r",
                        row.store_id,
                        row.msg_kind,
                        row.msg_id,
                        tg_msg_id,
                        text,
                    )
                    if tg_msg_id and row.edit_text and row.edit_text != text:
                        self.schedule_compact_edit(
                            tg_msg_id=tg_msg_id,
                            msg_id=row.msg_id,
                            store_id=row.store_id,
                            edit_text=row.edit_text,
                            edit_parse_mode=row.edit_parse_mode,
                        )
                except Exception as exc:
                    had_failure = True
                    last_error = str(exc)
                    log.error(
                        "Giving up for now on msg_id=%s after 3 attempts: %s", row.msg_id, exc
                    )
                    # Preserve strict ordering: stop flushing subsequent items until this one succeeds
                    break

        if had_failure and not self.stop_event.is_set():
            self.consecutive_flush_failures += 1
            if self.consecutive_flush_failures >= FLUSH_ALERT_THRESHOLD:
                await self.notifier.send_alert(
                    "tg_send_fail",
                    f"⚠️ xhs-bot 转发到主群连续失败（第 {self.consecutive_flush_failures} 轮），"
                    f"消息已暂存 SQLite 等待自动重试。\n错误：{last_error}",
                    cooldown_sec=1800,
                )
            log.info("Unsent messages remain in queue; scheduling retry in 25s")
            self.schedule_flush(delay_sec=25.0)
        elif not had_failure and self.consecutive_flush_failures == 0:
            await self.notifier.send_recovery(
                "tg_send_fail",
                "✅ xhs-bot 主群转发已恢复正常，积压消息已继续发送。",
            )

    async def record_api_error(self, reason: str) -> None:
        self.consecutive_errors += 1
        log.warning("XHS API error (%d consecutive): %s", self.consecutive_errors, reason)
        if self.consecutive_errors == 1 and not self.circuit_open:
            # First error (e.g. unread_count HTTP 500 on a stale page): refresh immediately
            if self._reload_cb is not None:
                await self._reload_cb(f"api-error-recovery ({reason})")
            return

        if self.consecutive_errors >= 2 and not self.circuit_open:
            self.circuit_open = True
            log.error("Circuit breaker OPEN: pausing automatic reloads until login recovers")
            alert = (
                "⚠️ xhs-bot 登录态可能已失效或接口持续异常，已暂停自动刷新。\n"
                f"原因：{reason}\n"
                f"请打开 {self.cfg.novnc_url} 检查并重新扫码（恢复登录后将自动继续）。"
            )
            await self.notifier.send_alert("circuit_open", alert)

    async def record_api_ok(self) -> None:
        was_open = self.circuit_open
        if self.circuit_open or self.consecutive_errors > 0:
            log.info("XHS API recovered; closing circuit breaker")
        self.consecutive_errors = 0
        self.circuit_open = False
        self.last_health_ok_ts = time.monotonic()
        if was_open:
            await self.notifier.send_recovery(
                "circuit_open",
                "✅ xhs-bot 小红书接口与登录态已恢复正常。",
            )

    def ingest_im_messages(self, raw_list: list[dict[str, Any]], source: str) -> int:
        raw_list_sorted = sorted(
            raw_list, key=lambda m: (int(m.get("created_at") or 0), int(m.get("store_id") or 0))
        )
        new_count = 0
        for raw_msg in raw_list_sorted:
            parsed = parse_im_message(
                raw_msg,
                self.cfg.allowed_sender_ids,
                message_prefix=self.cfg.message_prefix,
                forward_non_note=self.cfg.forward_non_note,
            )
            if parsed is None:
                continue
            if self.store.upsert_if_new(parsed):
                new_count += 1
                log.info(
                    "Captured [%s]: store_id=%d kind=%s type=%s title=%r comment=%r url=%s",
                    source,
                    parsed.store_id,
                    parsed.msg_kind,
                    parsed.note_type,
                    parsed.title,
                    parsed.comment_text,
                    parsed.forwarded_url or parsed.send_text[:40],
                )
        return new_count

    async def handle_history_payload(self, status: int, body: str) -> None:
        if status != 200:
            await self.record_api_error(f"messages/history HTTP {status}")
            return
        try:
            payload = json.loads(body)
        except json.JSONDecodeError as exc:
            await self.record_api_error(f"messages/history invalid JSON: {exc}")
            return

        if payload.get("code") != 0 or not payload.get("success"):
            await self.record_api_error(
                f"messages/history code={payload.get('code')} msg={payload.get('msg')}"
            )
            return

        await self.record_api_ok()
        raw_list = (payload.get("data") or {}).get("out_message_list") or []
        new_count = self.ingest_im_messages(raw_list, "history")
        if new_count > 0 or self.store.pending_messages():
            self.schedule_flush()

    async def handle_user_me_payload(self, status: int, body: str) -> None:
        if status != 200:
            await self.record_api_error(f"user/me HTTP {status}")
            return
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            return
        data = payload.get("data") or {}
        if payload.get("code") != 0 or data.get("guest") is True:
            await self.record_api_error(
                f"user/me guest={data.get('guest')} code={payload.get('code')}"
            )
        else:
            await self.record_api_ok()

    async def handle_unread_count_payload(self, status: int, body: str) -> None:
        """Passively monitor Xiaohongshu's own periodic unread_count poll as a login heartbeat."""
        if status != 200:
            await self.record_api_error(f"unread_count HTTP {status}")
            return
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            return
        if payload.get("code") != 0 or not payload.get("success"):
            await self.record_api_error(
                f"unread_count code={payload.get('code')} msg={payload.get('msg')}"
            )
        else:
            await self.record_api_ok()
            if self.store.pending_messages():
                self.schedule_flush(delay_sec=0.5)

    async def run_session(self, target: dict[str, Any]) -> None:
        ws_url = target["webSocketDebuggerUrl"]
        current_url = target.get("url", "")
        log.info("Attaching passive CDP to target=%s url=%s", target["id"], current_url)

        pending_reqs: dict[str, dict[str, Any]] = {}
        body_reqs: dict[int, dict[str, Any]] = {}
        rwp_ws_ids: set[str] = set()
        had_rwp_ws = False
        ws_recovery_task: asyncio.Task[None] | None = None
        next_id = 1

        async with websockets.connect(ws_url, max_size=20 * 1024 * 1024, ping_interval=30) as ws:
            async def cdp_send(method: str, params: dict[str, Any] | None = None) -> int:
                nonlocal next_id
                cid = next_id
                next_id += 1
                await ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
                return cid

            async def gentle_reload(reason: str) -> None:
                nonlocal ws_recovery_task
                if self.circuit_open:
                    log.debug("Skipping reload (%s): circuit breaker is open", reason)
                    return
                now = time.monotonic()
                if now - self.last_reload_ts < self.cfg.min_reload_gap_sec:
                    log.debug("Skipping reload (%s): within min_reload_gap", reason)
                    return
                if ws_recovery_task and not ws_recovery_task.done():
                    ws_recovery_task.cancel()
                    ws_recovery_task = None
                self.last_reload_ts = now
                if self.cfg.target_chat_url not in current_url:
                    log.info("Navigating tab to %s (%s)", self.cfg.target_chat_url, reason)
                    await cdp_send("Page.navigate", {"url": self.cfg.target_chat_url})
                else:
                    log.info("Reloading chat tab (%s)", reason)
                    await cdp_send("Page.reload", {"ignoreCache": False})

            def schedule_ws_recovery(reason: str, delay_sec: float) -> None:
                nonlocal ws_recovery_task
                if self.circuit_open:
                    return
                if ws_recovery_task and not ws_recovery_task.done():
                    ws_recovery_task.cancel()

                async def _recover() -> None:
                    try:
                        await asyncio.sleep(delay_sec)
                        await gentle_reload(reason)
                    except asyncio.CancelledError:
                        return
                    except Exception as exc:
                        log.warning("WS recovery reload failed (%s): %s", reason, exc)

                ws_recovery_task = asyncio.create_task(_recover())

            async def health_reload_loop() -> None:
                while not self.stop_event.is_set():
                    sleep_s = random.uniform(self.cfg.poll_min_sec, self.cfg.poll_max_sec)
                    try:
                        await asyncio.wait_for(self.stop_event.wait(), timeout=sleep_s)
                        return
                    except asyncio.TimeoutError:
                        pass
                    if self.circuit_open:
                        continue
                    await gentle_reload("periodic-health-check")

            self._reload_cb = gentle_reload
            await cdp_send("Network.enable")
            await cdp_send("Page.enable")

            if self.cdp_fail_count > 0:
                self.cdp_fail_count = 0
                await self.notifier.send_recovery(
                    "cdp_down",
                    "✅ xhs-bot 已重新连接 Chrome CDP 并恢复监听。",
                )

            # Initial sync ensures push WS attachment and catches up any offline messages
            await asyncio.sleep(0.5)
            await gentle_reload("startup-sync")

            health_task = asyncio.create_task(health_reload_loop())
            try:
                while not self.stop_event.is_set():
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                    except asyncio.TimeoutError:
                        continue

                    msg = json.loads(raw)
                    if "id" in msg and msg["id"] in body_reqs:
                        meta = body_reqs.pop(msg["id"])
                        if "error" in msg:
                            log.debug("getResponseBody error for %s: %s", meta["url"], msg["error"])
                            continue
                        body = (msg.get("result") or {}).get("body") or ""
                        kind = meta["kind"]
                        if kind == "history":
                            await self.handle_history_payload(meta["status"], body)
                        elif kind == "user_me":
                            await self.handle_user_me_payload(meta["status"], body)
                        elif kind == "unread_count":
                            await self.handle_unread_count_payload(meta["status"], body)
                        continue

                    method = msg.get("method")
                    params = msg.get("params") or {}

                    if method == "Page.frameNavigated":
                        frame = params.get("frame") or {}
                        if not frame.get("parentId") and frame.get("url"):
                            current_url = frame["url"]

                    elif method == "Network.responseReceived":
                        resp = params.get("response") or {}
                        url = resp.get("url") or ""
                        status = int(resp.get("status") or 0)
                        req_id = params.get("requestId")
                        if not req_id:
                            continue
                        if "/api/im/web/messages/history" in url:
                            pending_reqs[req_id] = {"url": url, "status": status, "kind": "history"}
                        elif "/api/sns/web/v2/user/me" in url:
                            pending_reqs[req_id] = {"url": url, "status": status, "kind": "user_me"}
                        elif "/api/sns/web/unread_count" in url:
                            pending_reqs[req_id] = {
                                "url": url,
                                "status": status,
                                "kind": "unread_count",
                            }

                    elif method == "Network.loadingFinished":
                        req_id = params.get("requestId")
                        if req_id in pending_reqs:
                            meta = pending_reqs.pop(req_id)
                            cid = await cdp_send("Network.getResponseBody", {"requestId": req_id})
                            body_reqs[cid] = meta

                    elif method == "Network.loadingFailed":
                        req_id = params.get("requestId")
                        pending_reqs.pop(req_id, None)

                    elif method == "Network.webSocketCreated":
                        ws_target_url = params.get("url") or ""
                        if "apppush-rws.xiaohongshu.com" in ws_target_url:
                            req_id = params.get("requestId")
                            if req_id:
                                is_unexpected_reconnect = (
                                    had_rwp_ws
                                    and (time.monotonic() - self.last_reload_ts) > RELOAD_QUIET_WINDOW_SEC
                                )
                                rwp_ws_ids.add(req_id)
                                had_rwp_ws = True
                                log.info("Observed XHS push WebSocket: %s", ws_target_url)
                                if is_unexpected_reconnect:
                                    log.warning(
                                        "XHS push WebSocket reconnected unexpectedly; scheduling history sync reload"
                                    )
                                    schedule_ws_recovery("ws-reconnect-sync", delay_sec=3.0)

                    elif method in ("Network.webSocketClosed", "Network.webSocketFrameError"):
                        req_id = params.get("requestId")
                        if req_id in rwp_ws_ids:
                            rwp_ws_ids.discard(req_id)
                            if (time.monotonic() - self.last_reload_ts) > RELOAD_QUIET_WINDOW_SEC:
                                err_msg = params.get("errorMessage") or method
                                log.warning(
                                    "XHS push WebSocket disconnected (%s); active=%d",
                                    err_msg,
                                    len(rwp_ws_ids),
                                )
                                if not rwp_ws_ids:
                                    schedule_ws_recovery("ws-closed-recovery", delay_sec=8.0)

                    elif method == "Network.webSocketFrameReceived":
                        req_id = params.get("requestId")
                        if req_id not in rwp_ws_ids:
                            continue
                        resp = params.get("response") or {}
                        payload_data = resp.get("payloadData") or ""
                        if self.cfg.ws_capture_path and len(payload_data) > 25:
                            try:
                                with self.cfg.ws_capture_path.open("a", encoding="utf-8") as fh:
                                    fh.write(
                                        json.dumps(
                                            {
                                                "ts": time.time(),
                                                "opcode": resp.get("opcode"),
                                                "len": len(payload_data),
                                                "data": payload_data,
                                            },
                                            ensure_ascii=False,
                                        )
                                        + "\n"
                                    )
                            except Exception:
                                pass

                        biz, im_msgs = decode_rwp_ws_frame(payload_data)
                        if biz == "im":
                            await self.record_api_ok()
                            if im_msgs:
                                new_count = self.ingest_im_messages(im_msgs, "ws")
                                if new_count > 0 or self.store.pending_messages():
                                    self.schedule_flush()
                            else:
                                log.warning(
                                    "Received biz=im WS frame (len=%d) with no decoded messages; reloading",
                                    len(payload_data),
                                )
                                await gentle_reload("ws-im-decode-fallback")
            finally:
                self._reload_cb = None
                health_task.cancel()
                if ws_recovery_task and not ws_recovery_task.done():
                    ws_recovery_task.cancel()

    async def run_forever(self) -> None:
        if self.store.pending_messages():
            await self.flush_pending()

        while not self.stop_event.is_set():
            try:
                target = await ensure_xhs_page_target(
                    self.cfg.cdp_host,
                    self.cfg.cdp_port,
                    self.cfg.target_chat_url,
                )
                if not target or not target.get("webSocketDebuggerUrl"):
                    self.cdp_fail_count += 1
                    log.warning(
                        "No XHS Chrome target available on %s:%d (attempt %d); retrying in 5s",
                        self.cfg.cdp_host,
                        self.cfg.cdp_port,
                        self.cdp_fail_count,
                    )
                    if self.cdp_fail_count >= CDP_ALERT_THRESHOLD:
                        await self.notifier.send_alert(
                            "cdp_down",
                            f"⚠️ xhs-bot 连续 {self.cdp_fail_count} 次无法找到或创建小红书标签页（CDP {self.cfg.cdp_host}:{self.cfg.cdp_port}）。\n"
                            f"请打开 {self.cfg.novnc_url} 或检查 `chrome.service` 状态。",
                            cooldown_sec=1800,
                        )
                    await asyncio.sleep(5)
                    continue
                await self.run_session(target)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.cdp_fail_count += 1
                log.warning(
                    "CDP session disconnected (attempt %d, %s); reconnecting in 5s",
                    self.cdp_fail_count,
                    exc,
                )
                if self.cdp_fail_count >= CDP_ALERT_THRESHOLD:
                    await self.notifier.send_alert(
                        "cdp_down",
                        f"⚠️ xhs-bot 连续 {self.cdp_fail_count} 次连接 Chrome CDP 失败。\n"
                        f"最近错误：{exc}\n"
                        f"请打开 {self.cfg.novnc_url} 检查 Chrome 服务状态。",
                        cooldown_sec=1800,
                    )
                try:
                    await asyncio.wait_for(self.stop_event.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    pass

        self.stop_event.set()
        if self._flush_delay_task and not self._flush_delay_task.done():
            self._flush_delay_task.cancel()
            await asyncio.gather(self._flush_delay_task, return_exceptions=True)
        if self._flush_task:
            await self._flush_task
        if self._edit_tasks:
            await asyncio.wait(list(self._edit_tasks), timeout=5.0)


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    cfg = Config.from_env()
    store = MessageStore(cfg.db_path)
    notifier = TelegramNotifier(cfg)
    daemon = XhsRelayDaemon(cfg, store, notifier)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, daemon.stop_event.set)
        except NotImplementedError:
            pass

    log.info(
        "Starting xhs-relay (senders=%s, chat=%s, alert_chat=%s, prefix=%r, forward_non_note=%s, health_reload=%d-%ds, dry_run=%s)",
        ",".join(sorted(cfg.allowed_sender_ids)),
        cfg.tg_chat_id,
        cfg.tg_alert_chat_id,
        cfg.message_prefix,
        cfg.forward_non_note,
        cfg.poll_min_sec,
        cfg.poll_max_sec,
        cfg.dry_run,
    )
    try:
        loop.run_until_complete(daemon.run_forever())
    except Exception as exc:
        tb = traceback.format_exc()
        log.critical("Fatal unhandled exception in xhs-relay:\n%s", tb)
        notifier.send_crash_alert_sync(
            f"🚨 xhs-bot 守护进程发生未预期致命异常即将重启：\n{type(exc).__name__}: {exc}"
        )
        raise
    finally:
        store.close()
        loop.close()
