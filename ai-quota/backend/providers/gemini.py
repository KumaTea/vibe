import asyncio
import json
from datetime import UTC, datetime

from backend.config import GeminiConfig
from backend.models import Window, WindowedSnapshot, clamp_percent, numeric, parse_timestamp, utc_string
from backend.providers.common import MAX_JSON, SignInRequired, cli, read_json_bytes


BUCKETS = {"gemini-5h": "5h", "gemini-weekly": "weekly"}
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def bucket_window(window_id: str, remaining: object, reset_time: object, *, fraction: bool = False) -> Window:
    reset = parse_timestamp(reset_time)
    value = numeric(remaining)
    if value is not None:
        value = clamp_percent(value * (100 if fraction else 1))
    return Window(id=window_id, remaining_pct=value, reset_at=utc_string(None if reset == EPOCH else reset))


def normalize(payload: dict, *, manual: bool = False) -> WindowedSnapshot:
    windows = []
    if manual and "windows" in payload:
        for item in payload["windows"]:
            window_id = item.get("id")
            if window_id in ("5h", "weekly"):
                windows.append(bucket_window(window_id, item.get("remaining_pct"), item.get("reset_at")))
    else:
        if payload.get("status") != "SUCCESS" or type(payload.get("num_turns")) is not int or payload["num_turns"] != 0:
            if payload.get("status") in ("AUTH_REQUIRED", "UNAUTHENTICATED"):
                raise SignInRequired
            raise ValueError("Invalid Antigravity usage response")
        for group in payload["command"]["data"]["groups"]:
            if group.get("name") == "Claude and GPT models":
                continue
            for item in group["buckets"]:
                bucket_id = item.get("id")
                if isinstance(bucket_id, str) and bucket_id.startswith("3p-"):
                    continue
                window_id = BUCKETS.get(bucket_id) if isinstance(bucket_id, str) else None
                if window_id is None and group.get("name") == "Gemini Models":
                    window_id = item.get("window")
                if window_id in ("5h", "weekly"):
                    windows.append(bucket_window(window_id, item.get("remaining_fraction"), item.get("reset_time"),
                                                 fraction=True))
    return WindowedSnapshot(windows=windows)


async def fetch(config: GeminiConfig) -> WindowedSnapshot:
    if config.snapshot_source == "disabled":
        raise ValueError("Source disabled")
    if config.snapshot_source == "manual_local":
        raw = await asyncio.to_thread(read_json_bytes, config.manual_snapshot_path)
        return normalize(json.loads(raw), manual=True)
    async with asyncio.timeout(20), cli("agy", "usage", "--json") as process:
        process.stdin.close()
        try:
            await process.stdout.readexactly(MAX_JSON + 1)
        except asyncio.IncompleteReadError as end:
            snapshot = normalize(json.loads(end.partial))
            if await process.wait() != 0:
                raise ValueError("Antigravity usage command failed")
            return snapshot
    raise ValueError("Antigravity response exceeds size limit")
