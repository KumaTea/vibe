"""Unit tests for the modular xhs_relay package."""

from __future__ import annotations

import asyncio
import json
import tempfile
import threading
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

from xhs_relay.cdp import find_xhs_page_target
from xhs_relay.config import Config
from xhs_relay.daemon import XhsRelayDaemon
from xhs_relay.models import PendingRow
from xhs_relay.parser import build_clean_note_url, parse_im_message, reorder_pending_rows
from xhs_relay.store import MessageStore
from xhs_relay.telegram import TelegramNotifier


def _make_cfg(tmp_dir: Path) -> Config:
    return Config(
        cdp_host="127.0.0.1",
        cdp_port=9222,
        allowed_sender_ids=frozenset({"sender1"}),
        target_chat_url="https://www.xiaohongshu.com/chat/sender1",
        tg_bot_token="123:fake",
        tg_chat_id="-1000000000001",
        tg_alert_chat_id="-1000000000002",
        tg_topic_id=None,
        message_prefix="/jx@ParseHubot",
        forward_non_note=True,
        db_path=tmp_dir / "messages.db",
        novnc_url="http://127.0.0.1:6080/",
        poll_min_sec=7200,
        poll_max_sec=14400,
        flush_delay_sec=0.0,
        edit_delay_sec=0.0,
        cluster_window_ms=2000,
        min_reload_gap_sec=30.0,
        alert_cooldown_sec=21600,
        ws_capture_path=None,
        dry_run=True,
    )


class TestParserAndCdp(unittest.TestCase):
    def test_find_xhs_page_target_never_hijacks_unrelated_tab(self) -> None:
        pages = [
            {"id": "1", "type": "page", "url": "https://github.com/"},
            {"id": "2", "type": "page", "url": "https://www.youtube.com/"},
        ]
        self.assertIsNone(find_xhs_page_target(pages))

    def test_find_xhs_page_target_prefers_chat_tab(self) -> None:
        pages = [
            {"id": "1", "type": "page", "url": "https://www.xiaohongshu.com/explore"},
            {"id": "2", "type": "page", "url": "https://www.xiaohongshu.com/chat/abc"},
        ]
        target = find_xhs_page_target(pages)
        self.assertIsNotNone(target)
        assert target is not None
        self.assertEqual(target["id"], "2")

    def test_clean_note_url_and_reorder(self) -> None:
        url, nid, token, xsec_source = build_clean_note_url(
            "xhsdiscover://item/000000000000000000000001?xsec_source=app_share&xsec_token=ABC=&foo=bar"
        )
        self.assertEqual(nid, "000000000000000000000001")
        self.assertEqual(token, "ABC=")
        self.assertEqual(xsec_source, "app_share")
        self.assertEqual(
            url,
            "https://www.xiaohongshu.com/explore/000000000000000000000001?xsec_source=app_share&xsec_token=ABC=&foo=bar",
        )
        rows = [
            PendingRow("m1", 10, 1, "text", 1000, "", "comment", ""),
            PendingRow("m2", 11, 3, "note", 1000, url, f"/jx {url}", ""),
        ]
        reordered = reorder_pending_rows(rows)
        self.assertEqual([r.msg_id for r in reordered], ["m2", "m1"])

    def test_parse_note_builds_full_url_and_clickable_edit(self) -> None:
        raw_msg = {
            "id": "msg_note_1",
            "sender_id": "sender1",
            "store_id": 32,
            "created_at": 1700000000000,
            "content": json.dumps(
                {
                    "content_type": 3,
                    "content": json.dumps(
                        {
                            "type": "note",
                            "id": "000000000000000000000002",
                            "title": "示例<笔记>标题",
                            "user": {"nickname": "示例作者"},
                            "link": "xhsdiscover://item/000000000000000000000002?xsec_source=app_share&xsec_token=TOK=",
                        }
                    ),
                }
            ),
        }
        parsed = parse_im_message(raw_msg, frozenset({"sender1"}), message_prefix="/jx@ParseHubot")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.msg_kind, "note")
        self.assertEqual(
            parsed.forwarded_url,
            "https://www.xiaohongshu.com/explore/000000000000000000000002?xsec_source=app_share&xsec_token=TOK=",
        )
        self.assertEqual(parsed.parse_mode, "")
        self.assertEqual(parsed.send_text, f"/jx@ParseHubot {parsed.forwarded_url}")
        self.assertEqual(parsed.edit_parse_mode, "HTML")
        self.assertEqual(
            parsed.edit_text,
            '<a href="https://www.xiaohongshu.com/explore/000000000000000000000002?xsec_source=app_share&amp;xsec_token=TOK=">示例&lt;笔记&gt;标题</a>',
        )

    def test_parse_untitled_note_falls_back_to_author(self) -> None:
        raw_msg = {
            "id": "msg_note_untitled",
            "sender_id": "sender1",
            "store_id": 30,
            "created_at": 1700000000000,
            "content": json.dumps(
                {
                    "content_type": 3,
                    "content": json.dumps(
                        {
                            "type": "note",
                            "id": "000000000000000000000003",
                            "title": "",
                            "user": {"nickname": "测试作者"},
                            "link": "xhsdiscover://item/000000000000000000000003?xsec_token=TOK",
                        }
                    ),
                }
            ),
        }
        parsed = parse_im_message(raw_msg, frozenset({"sender1"}), message_prefix="/jx@ParseHubot")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertIn(">测试作者 的小红书笔记</a>", parsed.edit_text)

    def test_parse_share_comment(self) -> None:
        raw_msg = {
            "id": "msg1",
            "sender_id": "sender1",
            "store_id": 5,
            "created_at": 1700000000000,
            "content": json.dumps(
                {
                    "content_type": 3,
                    "content": json.dumps(
                        {
                            "type": "shareComment",
                            "id": "000000000000000000000001",
                            "title": "原帖标题",
                            "link": "https://www.xiaohongshu.com/explore/000000000000000000000001?xsec_token=TOK&anchorCommentId=123",
                            "realCommentContent": "Great <comment>!",
                        }
                    ),
                }
            ),
        }
        parsed = parse_im_message(raw_msg, frozenset({"sender1"}), message_prefix="/jx@Bot")
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.msg_kind, "share_comment")
        self.assertEqual(parsed.parse_mode, "HTML")
        self.assertIn("anchorCommentId=123", parsed.forwarded_url)
        self.assertIn("<blockquote>Great &lt;comment&gt;!</blockquote>", parsed.send_text)
        self.assertEqual(parsed.edit_parse_mode, "HTML")
        self.assertTrue(parsed.edit_text.startswith('<a href="'))
        self.assertIn('>原帖标题</a>\n\n<blockquote>Great &lt;comment&gt;!</blockquote>', parsed.edit_text)


class TestApiErrorReloadAndAlerting(unittest.IsolatedAsyncioTestCase):
    async def test_unread_poll_during_send_preserves_first_receipt_and_edit(self) -> None:
        with tempfile.TemporaryDirectory() as td, closing(MessageStore(Path(td) / "messages.db")) as store:
            cfg = replace(_make_cfg(Path(td)), dry_run=False)
            notifier = TelegramNotifier(cfg)
            daemon = XhsRelayDaemon(cfg, store, notifier)
            raw_msg = {
                "id": "msg_in_flight",
                "sender_id": "sender1",
                "store_id": 105,
                "content": json.dumps({
                    "content_type": 3,
                    "content": json.dumps({
                        "link": "https://www.xiaohongshu.com/explore/abc",
                        "title": "Note",
                    }),
                }),
            }
            self.assertEqual(daemon.ingest_im_messages([raw_msg], "ws"), 1)

            loop = asyncio.get_running_loop()
            accepted = asyncio.Event()
            release_response = threading.Event()
            receipts = iter((10001, 10002))

            def send_with_delayed_first_receipt(*args: object) -> int:
                receipt = next(receipts)
                if receipt == 10001:
                    loop.call_soon_threadsafe(accepted.set)
                    if not release_response.wait(timeout=5):
                        raise AssertionError("test did not release the Telegram response")
                return receipt

            with (
                patch("xhs_relay.telegram.tg_send_message_sync", side_effect=send_with_delayed_first_receipt) as send,
                patch.object(notifier, "edit_message", new_callable=AsyncMock, return_value=True) as edit,
            ):
                daemon.schedule_flush()
                try:
                    await asyncio.wait_for(accepted.wait(), timeout=2)
                    await daemon.handle_unread_count_payload(200, '{"code": 0, "success": true}')
                    queued_flush = daemon._flush_delay_task
                finally:
                    release_response.set()

                self.assertIsNotNone(queued_flush)
                await queued_flush
                await asyncio.gather(*daemon._edit_tasks)
                send.assert_called_once()
                edit.assert_awaited_once_with(
                    10001,
                    '<a href="https://www.xiaohongshu.com/explore/abc">Note</a>',
                    parse_mode="HTML",
                )
                saved = store.conn.execute(
                    "SELECT tg_message_id FROM messages WHERE msg_id = 'msg_in_flight'"
                ).fetchone()
                self.assertEqual(saved, (10001,))

    async def test_rescheduling_waiter_keeps_active_flush_and_drains_new_rows(self) -> None:
        with tempfile.TemporaryDirectory() as td, closing(MessageStore(Path(td) / "messages.db")) as store:
            cfg = _make_cfg(Path(td))
            notifier = TelegramNotifier(cfg)
            daemon = XhsRelayDaemon(cfg, store, notifier)
            started = asyncio.Event()
            response = asyncio.Event()

            def message(number: int) -> dict:
                return {
                    "id": f"msg_{number}",
                    "sender_id": "sender1",
                    "store_id": number,
                    "content": json.dumps({"content_type": 1, "content": f"text {number}"}),
                }

            async def send(text: str, **kwargs: object) -> int:
                if text == "text 1":
                    started.set()
                    await response.wait()
                    return 101
                return 102

            with patch.object(notifier, "send_message", side_effect=send) as send_mock:
                daemon.ingest_im_messages([message(1)], "ws")
                daemon.schedule_flush()
                await asyncio.wait_for(started.wait(), timeout=2)
                active_flush = daemon._flush_task

                daemon.ingest_im_messages([message(2)], "ws")
                daemon.schedule_flush()
                waiting_flush = daemon._flush_delay_task
                await asyncio.sleep(0)  # Let the delayed task begin waiting on the active flush.
                daemon.schedule_flush()
                queued_flush = daemon._flush_delay_task
                await asyncio.gather(waiting_flush, return_exceptions=True)
                self.assertTrue(waiting_flush.cancelled())
                self.assertFalse(active_flush.done())

                response.set()
                await asyncio.wait_for(queued_flush, timeout=2)
                self.assertEqual([call.args[0] for call in send_mock.await_args_list], ["text 1", "text 2"])
                self.assertFalse(store.pending_messages())

    async def test_first_500_reloads_second_opens_circuit_and_alerts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(Path(td))
            store = MessageStore(cfg.db_path)
            notifier = TelegramNotifier(cfg)
            daemon = XhsRelayDaemon(cfg, store, notifier)

            reload_mock = AsyncMock()
            daemon._reload_cb = reload_mock

            with patch.object(notifier, "send_message", new_callable=AsyncMock) as send_mock:
                # 1st 500 error -> reload, no circuit break, no alert
                await daemon.record_api_error("unread_count HTTP 500")
                reload_mock.assert_awaited_once()
                self.assertFalse(daemon.circuit_open)
                send_mock.assert_not_awaited()

                # 2nd consecutive error -> circuit opens, alert sent to TG_ALERT_CHAT_ID
                await daemon.record_api_error("unread_count HTTP 500")
                self.assertTrue(daemon.circuit_open)
                send_mock.assert_awaited_once()
                self.assertEqual(send_mock.call_args.kwargs["chat_id"], "-1000000000002")

                # Recovery -> closes circuit & sends recovery notice
                await daemon.record_api_ok()
                self.assertFalse(daemon.circuit_open)
                self.assertEqual(send_mock.await_count, 2)
                self.assertIn("恢复正常", send_mock.call_args.args[0])
            store.close()

    async def test_flush_sends_full_url_then_edits_to_clickable_title(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = _make_cfg(Path(td))
            store = MessageStore(cfg.db_path)
            notifier = TelegramNotifier(cfg)
            daemon = XhsRelayDaemon(cfg, store, notifier)

            raw_msg = {
                "id": "msg_edit_flow",
                "sender_id": "sender1",
                "store_id": 100,
                "created_at": 1700000000000,
                "content": json.dumps(
                    {
                        "content_type": 3,
                        "content": json.dumps(
                            {
                                "type": "note",
                                "id": "000000000000000000000002",
                                "title": "示例笔记标题",
                                "link": "xhsdiscover://item/000000000000000000000002?xsec_source=app_share&xsec_token=TOK=",
                            }
                        ),
                    }
                ),
            }
            self.assertEqual(daemon.ingest_im_messages([raw_msg], "ws"), 1)

            with (
                patch.object(notifier, "send_message", new_callable=AsyncMock, return_value=777) as send_mock,
                patch.object(notifier, "edit_message", new_callable=AsyncMock, return_value=True) as edit_mock,
            ):
                await daemon.flush_pending()
                if daemon._edit_tasks:
                    await asyncio.gather(*list(daemon._edit_tasks))

                send_mock.assert_awaited_once_with(
                    "/jx@ParseHubot https://www.xiaohongshu.com/explore/000000000000000000000002?xsec_source=app_share&xsec_token=TOK=",
                    parse_mode="",
                )
                edit_mock.assert_awaited_once_with(
                    777,
                    '<a href="https://www.xiaohongshu.com/explore/000000000000000000000002?xsec_source=app_share&amp;xsec_token=TOK=">示例笔记标题</a>',
                    parse_mode="HTML",
                )
            store.close()


if __name__ == "__main__":
    unittest.main()
