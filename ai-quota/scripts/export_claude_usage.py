#!/usr/bin/env python3
"""Extract historical daily token usage from local Claude Code JSONL transcripts (`~/.claude/projects`).

Pure Python stdlib, read-only, deduplicated by `(requestId, message.id)` (keeping max total tokens
per streamed message). Emits a strictly sanitized `{schema_version, unit, timezone, synced_at, daily}`
JSON archive containing only calendar dates and integer token totals (no prompts, paths, or PII).

Usage:
  uv run python scripts/export_claude_usage.py --out data/claude-usage.json
  uv run python scripts/export_claude_usage.py --merge-json other_host.json --out data/claude-usage.json
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


FIXED_TZ_FALLBACKS: dict[str, timezone] = {
    "UTC": UTC,
    "Etc/UTC": UTC,
    "Asia/Shanghai": timezone(timedelta(hours=8)),
    "Asia/Chongqing": timezone(timedelta(hours=8)),
    "Asia/Hong_Kong": timezone(timedelta(hours=8)),
    "Asia/Taipei": timezone(timedelta(hours=8)),
    "Asia/Singapore": timezone(timedelta(hours=8)),
    "Asia/Tokyo": timezone(timedelta(hours=9)),
    "Asia/Seoul": timezone(timedelta(hours=9)),
}


def resolve_tz(tz_name: str) -> tzinfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        if tz_name in FIXED_TZ_FALLBACKS:
            return FIXED_TZ_FALLBACKS[tz_name]
        raise SystemExit(f"Timezone '{tz_name}' unavailable without tzdata.") from None


def parse_iso_day(ts: object, tz: tzinfo) -> str | None:
    if not isinstance(ts, str) or len(ts) < 10:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(tz).strftime("%Y-%m-%d")
    except ValueError:
        return None


def scan_claude_projects(projects_dir: Path, tz: tzinfo) -> tuple[dict[str, tuple[str, int]], dict[str, int], int]:
    """Return `(keyed_messages, unkeyed_daily, file_count)`.

    `keyed_messages` maps `"<requestId>|<messageId>" -> (YYYY-MM-DD, total_tokens)` so multiple hosts
    can be merged losslessly with exact deduplication before summing into daily totals.
    """
    by_key: dict[str, tuple[str, int]] = {}
    nokey: dict[str, int] = defaultdict(int)
    file_count = 0
    if not projects_dir.is_dir():
        return by_key, dict(nokey), 0

    for jsonl in sorted(projects_dir.rglob("*.jsonl")):
        file_count += 1
        try:
            mtime_day = datetime.fromtimestamp(jsonl.stat().st_mtime, tz=tz).strftime("%Y-%m-%d")
            with jsonl.open("r", encoding="utf-8", errors="ignore") as fp:
                for line in fp:
                    if '"usage"' not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    msg = obj.get("message") if isinstance(obj.get("message"), dict) else None
                    usage = (msg.get("usage") if msg else None) or obj.get("usage")
                    if not isinstance(usage, dict):
                        continue
                    total = (
                        int(usage.get("input_tokens") or 0)
                        + int(usage.get("cache_creation_input_tokens") or 0)
                        + int(usage.get("cache_read_input_tokens") or 0)
                        + int(usage.get("output_tokens") or 0)
                    )
                    if total <= 0:
                        continue
                    day = parse_iso_day(obj.get("timestamp"), tz) or mtime_day
                    req_id = obj.get("requestId") or ""
                    msg_id = (msg.get("id") if msg else None) or ""
                    if req_id or msg_id:
                        k = f"{req_id}|{msg_id}"
                        prev = by_key.get(k)
                        if prev is None or total > prev[1]:
                            by_key[k] = (day, total)
                    else:
                        nokey[day] += total
        except OSError:
            continue

    return by_key, dict(nokey), file_count


def aggregate_daily(by_key: dict[str, tuple[str, int]], nokey: dict[str, int]) -> dict[str, int]:
    totals: dict[str, int] = defaultdict(int)
    for day, tok in by_key.values():
        if tok > 0:
            totals[day] += tok
    for day, tok in nokey.items():
        if tok > 0:
            totals[day] += tok
    return {d: int(v) for d, v in sorted(totals.items()) if v > 0}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export historical Claude Code daily token usage.")
    parser.add_argument(
        "--projects-dir",
        type=Path,
        default=Path.home() / ".claude" / "projects",
        help="Path to Claude Code projects dir (default: ~/.claude/projects)",
    )
    parser.add_argument("--timezone", default="Asia/Shanghai", help="IANA timezone (default: Asia/Shanghai)")
    parser.add_argument("--merge-json", type=Path, action="append", default=[], help="Optional extra daily JSON(s) to merge")
    parser.add_argument("--out", type=Path, default=None, help="Output JSON file path")
    args = parser.parse_args(argv)

    tz = resolve_tz(args.timezone)
    by_key, nokey, file_count = scan_claude_projects(args.projects_dir.expanduser(), tz)
    daily = aggregate_daily(by_key, nokey)

    for extra_path in args.merge_json:
        extra = json.loads(extra_path.read_text(encoding="utf-8-sig"))
        for day, val in (extra.get("daily") or {}).items():
            if isinstance(day, str) and isinstance(val, (int, float)) and val > 0:
                daily[day] = daily.get(day, 0) + int(round(val))

    daily = {d: int(v) for d, v in sorted(daily.items()) if v > 0}
    payload = {
        "schema_version": 1,
        "unit": "tokens",
        "timezone": args.timezone,
        "synced_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "daily": daily,
    }
    span = f"{next(iter(daily))} .. {next(reversed(daily))}" if daily else "none"
    print(
        f"Claude archive: {file_count} jsonl files | {len(by_key)} unique msgs | "
        f"{len(daily)} active days ({span}) | {sum(daily.values()):,} tokens"
    )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
