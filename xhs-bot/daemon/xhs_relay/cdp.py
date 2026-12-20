"""Chrome DevTools Protocol target discovery and dedicated tab creation."""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.parse
import urllib.request
from typing import Any

import websockets

log = logging.getLogger("xhs-relay")

BLANK_URLS = ("about:blank", "chrome://newtab/", "chrome://new-tab-page/")


def list_page_targets(host: str, port: int) -> list[dict[str, Any]]:
    url = f"http://{host}:{port}/json/list"
    with urllib.request.urlopen(url, timeout=5) as resp:
        targets = json.loads(resp.read().decode("utf-8"))
    return [t for t in targets if t.get("type") == "page"]


def find_xhs_page_target(pages: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Return an existing Xiaohongshu tab without ever hijacking unrelated tabs."""
    for t in pages:
        if "xiaohongshu.com/chat" in (t.get("url") or ""):
            return t
    for t in pages:
        if "xiaohongshu.com" in (t.get("url") or ""):
            return t
    return None


def _open_tab_via_http(host: str, port: int, target_url: str) -> dict[str, Any] | None:
    encoded = urllib.parse.quote(target_url, safe=":/?&=%-_.")
    req = urllib.request.Request(
        f"http://{host}:{port}/json/new?{encoded}",
        method="PUT",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if isinstance(data, dict) and data.get("webSocketDebuggerUrl"):
            return data
    return None


async def _open_tab_via_browser_ws(host: str, port: int, target_url: str) -> str | None:
    def _get_browser_ws() -> str | None:
        with urllib.request.urlopen(f"http://{host}:{port}/json/version", timeout=5) as resp:
            ver = json.loads(resp.read().decode("utf-8"))
        return ver.get("webSocketDebuggerUrl")

    browser_ws = await asyncio.to_thread(_get_browser_ws)
    if not browser_ws:
        return None
    async with websockets.connect(browser_ws, open_timeout=5) as ws:
        await ws.send(
            json.dumps(
                {
                    "id": 1,
                    "method": "Target.createTarget",
                    "params": {"url": target_url},
                }
            )
        )
        raw = await ws.recv()
        reply = json.loads(raw)
        return (reply.get("result") or {}).get("targetId")


async def ensure_xhs_page_target(
    host: str, port: int, target_chat_url: str
) -> dict[str, Any] | None:
    """Locate an existing XHS tab or create a dedicated tab without touching other tabs."""
    pages = await asyncio.to_thread(list_page_targets, host, port)
    existing = find_xhs_page_target(pages)
    if existing:
        return existing

    # Only reuse a blank/newtab page if it is the sole open tab (fresh Chrome startup)
    if len(pages) == 1:
        sole_url = (pages[0].get("url") or "").strip()
        if any(sole_url.startswith(prefix) for prefix in BLANK_URLS) or not sole_url:
            log.info("Reusing sole blank tab (%s) for XHS chat", sole_url or "<empty>")
            return pages[0]

    # Otherwise create a brand-new dedicated tab so other user/automation tabs stay untouched
    log.info("No XHS tab found among %d open tab(s); creating dedicated XHS tab", len(pages))
    try:
        created = await asyncio.to_thread(_open_tab_via_http, host, port, target_chat_url)
        if created:
            log.info("Created dedicated XHS tab via /json/new: id=%s", created.get("id"))
            return created
    except Exception as exc:
        log.debug("PUT /json/new failed (%s); falling back to Target.createTarget", exc)

    target_id = await _open_tab_via_browser_ws(host, port, target_chat_url)
    if target_id:
        refreshed_pages = await asyncio.to_thread(list_page_targets, host, port)
        for t in refreshed_pages:
            if t.get("id") == target_id:
                log.info("Created dedicated XHS tab via Target.createTarget: id=%s", target_id)
                return t
    return find_xhs_page_target(await asyncio.to_thread(list_page_targets, host, port))
