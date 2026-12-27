"""Read-only Antigravity local conversation SQLite token extractor & manual snapshot loader.

Zero external dependencies: uses only Python stdlib (`sqlite3`, `json`, `zoneinfo`)
and a minimal wire-format Protobuf scanner to extract per-step token counts from
Antigravity `conversations/*.db` files (`steps.metadata` -> `f1` Timestamp, `f9` ModelUsage).
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from backend.models import numeric, parse_calendar_date, parse_timestamp
from backend.providers.common import MAX_JSON, read_json_bytes


LOGGER = logging.getLogger(__name__)


def _decode_varint(data: memoryview, pos: int) -> tuple[int, int]:
    val = 0
    shift = 0
    n = len(data)
    while pos < n:
        b = data[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7
        if shift > 70:
            raise ValueError("Malformed protobuf varint")
    raise ValueError("Truncated protobuf varint")


def _iter_fields(blob: bytes | memoryview):
    mv = memoryview(blob)
    n = len(mv)
    pos = 0
    while pos < n:
        tag, pos = _decode_varint(mv, pos)
        field_num = tag >> 3
        wire_type = tag & 0x7
        if field_num == 0:
            raise ValueError("Invalid protobuf field number 0")
        if wire_type == 0:
            val, pos = _decode_varint(mv, pos)
            yield field_num, 0, val
        elif wire_type == 1:
            if pos + 8 > n:
                raise ValueError("Truncated fixed64")
            yield field_num, 1, mv[pos : pos + 8]
            pos += 8
        elif wire_type == 2:
            length, pos = _decode_varint(mv, pos)
            if pos + length > n:
                raise ValueError("Truncated length-delimited field")
            yield field_num, 2, mv[pos : pos + length]
            pos += length
        elif wire_type == 5:
            if pos + 4 > n:
                raise ValueError("Truncated fixed32")
            yield field_num, 5, mv[pos : pos + 4]
            pos += 4
        else:
            raise ValueError(f"Unsupported wire type {wire_type}")


def _extract_step_usage(meta_blob: bytes) -> tuple[int, int, str] | None:
    """Extract (unix_seconds, total_tokens, response_id) from a `steps.metadata` protobuf blob.

    Verified Antigravity wire layout:
    - `metadata.f1`: google.protobuf.Timestamp (`f1` = unix seconds)
    - `metadata.f9`: ModelUsage submessage:
      - `f2`: uncached input tokens
      - `f5`: cache-read input tokens
      - `f3`: total output tokens (= `f9` thinking + `f10` text)
      - `f7`: unique response_id string
    """
    ts_sec: int | None = None
    usage_mv: memoryview | None = None
    try:
        for fnum, wtype, val in _iter_fields(meta_blob):
            if fnum == 1 and wtype == 2 and ts_sec is None:
                for tfnum, twtype, tval in _iter_fields(val):
                    if tfnum == 1 and twtype == 0:
                        ts_sec = int(tval)
                        break
            elif fnum == 9 and wtype == 2:
                usage_mv = val
    except ValueError:
        return None

    if ts_sec is None or ts_sec <= 0 or usage_mv is None:
        return None

    uncached_in = 0
    cache_read = 0
    output_tok = 0
    rid = ""
    try:
        for fnum, wtype, val in _iter_fields(usage_mv):
            if wtype == 0:
                if fnum == 2:
                    uncached_in = int(val)
                elif fnum == 3:
                    output_tok = int(val)
                elif fnum == 5:
                    cache_read = int(val)
            elif fnum == 7 and wtype == 2:
                rid = bytes(val).decode("utf-8", errors="replace")
    except ValueError:
        return None

    total = uncached_in + cache_read + output_tok
    if total <= 0:
        return None
    return ts_sec, total, rid


def extract_db_records(db_path: Path, tz: ZoneInfo) -> list[tuple[str, int, str]]:
    """Read a single Antigravity conversation SQLite DB read-only.

    Returns a list of `(YYYY-MM-DD, total_tokens, response_id)` tuples.
    """
    records: list[tuple[str, int, str]] = []
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=2.0)
    try:
        has_steps = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='steps'"
        ).fetchone()
        if not has_steps:
            return records
        for (meta,) in conn.execute("SELECT metadata FROM steps WHERE metadata IS NOT NULL"):
            if not isinstance(meta, (bytes, bytearray, memoryview)):
                continue
            item = _extract_step_usage(bytes(meta))
            if item is None:
                continue
            ts_sec, tokens, rid = item
            try:
                day = datetime.fromtimestamp(ts_sec, tz=timezone.utc).astimezone(tz).strftime("%Y-%m-%d")
            except (OSError, OverflowError, ValueError):
                continue
            records.append((day, tokens, rid))
    finally:
        conn.close()
    return records


def scan_conversations_dir(
    conv_dir: Path,
    tz_name: str = "Asia/Shanghai",
    *,
    file_cache: dict[str, dict] | None = None,
) -> tuple[dict[str, int], dict[str, dict], dict[str, int]]:
    """Scan all `*.db` files in `conv_dir` read-only with optional incremental file cache.

    Returns `(daily_tokens, updated_file_cache, stats)`.
    """
    tz = ZoneInfo(tz_name)
    prev_cache = file_cache if isinstance(file_cache, dict) else {}
    next_cache: dict[str, dict] = {}
    stats = {"scanned_dbs": 0, "cached_dbs": 0, "error_dbs": 0, "unique_calls": 0}

    if not conv_dir.is_dir():
        return {}, next_cache, stats

    seen_rids: set[str] = set()
    daily: dict[str, int] = {}

    for db_path in sorted(conv_dir.glob("*.db")):
        try:
            st = db_path.stat()
        except OSError:
            stats["error_dbs"] += 1
            continue
        key = db_path.name
        cached = prev_cache.get(key)
        records: list[tuple[str, int, str]]
        if (
            isinstance(cached, dict)
            and cached.get("mtime_ns") == st.st_mtime_ns
            and cached.get("size") == st.st_size
            and isinstance(cached.get("records"), list)
        ):
            records = [
                (str(r[0]), int(r[1]), str(r[2]))
                for r in cached["records"]
                if isinstance(r, (list, tuple)) and len(r) == 3
            ]
            stats["cached_dbs"] += 1
        else:
            try:
                records = extract_db_records(db_path, tz)
                stats["scanned_dbs"] += 1
            except (sqlite3.Error, OSError, ValueError):
                stats["error_dbs"] += 1
                LOGGER.warning("Skipped unreadable Antigravity DB: %s", db_path.name)
                continue

        next_cache[key] = {
            "mtime_ns": st.st_mtime_ns,
            "size": st.st_size,
            "records": [[d, t, r] for d, t, r in records],
        }
        for day, tokens, rid in records:
            if rid:
                if rid in seen_rids:
                    continue
                seen_rids.add(rid)
            if tokens > 0:
                daily[day] = daily.get(day, 0) + tokens
                stats["unique_calls"] += 1

    return daily, next_cache, stats


def load_manual_usage(path: Path) -> tuple[dict[str, float] | None, datetime | None]:
    """Load strictly sanitized manual daily usage JSON (`{synced_at, daily: {YYYY-MM-DD: int}}`)."""
    try:
        raw = read_json_bytes(path, limit=MAX_JSON)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError):
        LOGGER.warning("Gemini manual usage file could not be read")
        return None, None

    try:
        doc = json.loads(raw)
        if not isinstance(doc, dict):
            raise ValueError("Invalid manual usage root")
        raw_daily = doc.get("daily")
        if not isinstance(raw_daily, dict):
            raise ValueError("Invalid manual usage daily map")
        daily: dict[str, float] = {}
        for raw_day, raw_val in raw_daily.items():
            day = parse_calendar_date(raw_day)
            val = numeric(raw_val)
            if day is None or val is None or val < 0:
                continue
            if val > 0:
                daily[day] = float(int(round(val)))
        synced_at = parse_timestamp(doc.get("synced_at"))
        return daily, synced_at
    except (ValueError, TypeError, KeyError):
        LOGGER.warning("Gemini manual usage JSON is invalid")
        return None, None


def merge_daily_totals(*sources: dict[str, int | float] | None) -> dict[str, float]:
    merged: dict[str, float] = {}
    for src in sources:
        if not src:
            continue
        for day, val in src.items():
            if val > 0:
                merged[day] = merged.get(day, 0.0) + float(val)
    return merged
