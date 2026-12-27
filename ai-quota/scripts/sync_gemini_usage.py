#!/usr/bin/env python3
"""Incrementally extract daily Antigravity (Gemini) token usage from local SQLite conversations
and optionally push a strictly sanitized `{date: tokens}` JSON snapshot over SSH to ai-quota.

Zero external dependencies (Python 3.11+ stdlib only).
Never uploads conversation titles, paths, prompts, IDs, or any PII — only calendar dates and integer token totals.

Usage examples:
  # Dry-run summary on this machine:
  uv run python scripts/sync_gemini_usage.py --dry-run

  # Push via CLI flags:
  uv run python scripts/sync_gemini_usage.py --ssh-target user@host --remote-path ~/ai-quota/data/gemini-usage.json

  # Push via local gitignored config file (defaults to data/sync-gemini.json if present):
  uv run python scripts/sync_gemini_usage.py
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


SCRIPT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOCAL_CONFIG = SCRIPT_ROOT / "data" / "sync-gemini.json"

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
        raise SystemExit(
            f"Timezone '{tz_name}' unavailable without tzdata. "
            "Run via `uv run --with tzdata ...` or use Asia/Shanghai / UTC."
        ) from None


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


def _extract_db_records(db_path: Path, tz: tzinfo) -> list[tuple[str, int, str]]:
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


def default_state_path() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "ai-quota" / "gemini-usage-state.json"


def load_state(path: Path, tz_name: str) -> dict[str, dict]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and doc.get("version") == 1 and doc.get("timezone") == tz_name:
            files = doc.get("files")
            if isinstance(files, dict):
                return files
    except (OSError, ValueError):
        pass
    return {}


def save_state(path: Path, tz_name: str, files: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": 1, "timezone": tz_name, "files": files}
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as fp:
            tmp = Path(fp.name)
            json.dump(payload, fp, ensure_ascii=False, separators=(",", ":"))
        tmp.replace(path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def scan_incremental(
    conv_dir: Path, tz_name: str, prev_files: dict[str, dict],
) -> tuple[dict[str, int], dict[str, dict], dict[str, int]]:
    tz = resolve_tz(tz_name)
    next_files: dict[str, dict] = {}
    stats = {"scanned": 0, "cached": 0, "errors": 0, "unique_calls": 0}
    seen_rids: set[str] = set()
    daily: dict[str, int] = {}

    if not conv_dir.is_dir():
        raise FileNotFoundError(f"Conversations directory not found: {conv_dir}")

    for db_path in sorted(conv_dir.glob("*.db")):
        try:
            st = db_path.stat()
        except OSError:
            stats["errors"] += 1
            continue
        key = db_path.name
        cached = prev_files.get(key)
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
            stats["cached"] += 1
        else:
            try:
                records = _extract_db_records(db_path, tz)
                stats["scanned"] += 1
            except (sqlite3.Error, OSError, ValueError):
                stats["errors"] += 1
                continue

        next_files[key] = {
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

    return daily, next_files, stats


def upload_via_ssh(
    payload_bytes: bytes,
    ssh_target: str,
    remote_path: str,
    *,
    ssh_key: str | None = None,
    host_key_alias: str | None = None,
) -> None:
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
    if host_key_alias:
        cmd.extend(["-o", f"HostKeyAlias={host_key_alias}"])
    if ssh_key:
        cmd.extend(["-i", ssh_key])
    # Expand leading ~/ on remote host safely while quoting the rest
    if remote_path.startswith("~/"):
        quoted_target = '"$HOME"/' + shlex.quote(remote_path[2:])
    else:
        quoted_target = shlex.quote(remote_path)
    remote_cmd = (
        f"sh -c 'set -e; target={quoted_target}; mkdir -p \"$(dirname \"$target\")\"; "
        "tmp=\"$target.tmp.$$\"; umask 077; cat > \"$tmp\"; mv \"$tmp\" \"$target\"'"
    )
    cmd.extend([ssh_target, remote_cmd])
    result = subprocess.run(cmd, input=payload_bytes, capture_output=True)
    if result.returncode != 0:
        err = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"SSH upload failed (rc={result.returncode}): {err}")


def load_local_config(path: Path | None) -> dict:
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Failed to read sync config {path}: {exc}") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Incrementally aggregate local Antigravity token usage and sync to ai-quota."
    )
    parser.add_argument("--config", type=Path, default=None, help="Optional JSON config (default: data/sync-gemini.json if present)")
    parser.add_argument("--conversations-dir", type=Path, default=None, help="Antigravity conversations dir (default: ~/.gemini/antigravity/conversations)")
    parser.add_argument("--state-file", type=Path, default=None, help="Local incremental state file")
    parser.add_argument("--timezone", default=None, help="IANA timezone for daily buckets (default: Asia/Shanghai)")
    parser.add_argument("--days", type=int, default=None, help="Max rolling days to emit in JSON (default: 365)")
    parser.add_argument("--out", type=Path, default=None, help="Optional local output JSON file")
    parser.add_argument("--ssh-target", default=None, help="SSH destination (e.g. user@host)")
    parser.add_argument("--ssh-key", default=None, help="Optional SSH private key path")
    parser.add_argument("--ssh-host-key-alias", default=None, help="Optional SSH HostKeyAlias")
    parser.add_argument("--remote-path", default=None, help="Remote JSON path (default: ~/ai-quota/data/gemini-usage.json)")
    parser.add_argument("--dry-run", action="store_true", help="Scan and print summary without uploading or writing --out")
    args = parser.parse_args(argv)

    cfg_path = args.config if args.config is not None else (DEFAULT_LOCAL_CONFIG if DEFAULT_LOCAL_CONFIG.is_file() else None)
    cfg = load_local_config(cfg_path)

    tz_name = args.timezone or cfg.get("timezone") or "Asia/Shanghai"
    days = args.days if args.days is not None else int(cfg.get("days", 365))
    conv_dir = (args.conversations_dir or Path(cfg.get("conversations_dir", "~/.gemini/antigravity/conversations"))).expanduser()
    state_file = (args.state_file or Path(cfg.get("state_file", default_state_path()))).expanduser()
    out_path = args.out or (Path(cfg["out"]).expanduser() if cfg.get("out") else None)
    ssh_target = args.ssh_target or os.environ.get("AI_QUOTA_SYNC_SSH_TARGET") or cfg.get("ssh_target")
    ssh_key = args.ssh_key or os.environ.get("AI_QUOTA_SYNC_SSH_KEY") or cfg.get("ssh_key")
    host_key_alias = args.ssh_host_key_alias or os.environ.get("AI_QUOTA_SYNC_HOST_KEY_ALIAS") or cfg.get("ssh_host_key_alias")
    remote_path = args.remote_path or os.environ.get("AI_QUOTA_SYNC_REMOTE_PATH") or cfg.get("remote_path") or "~/ai-quota/data/gemini-usage.json"

    prev_files = load_state(state_file, tz_name)
    daily_all, next_files, stats = scan_incremental(conv_dir, tz_name, prev_files)

    now_utc = datetime.now(UTC)
    today_local = now_utc.astimezone(resolve_tz(tz_name)).date()
    cutoff = (today_local - timedelta(days=max(1, days) - 1)).isoformat()
    daily_filtered = {d: int(v) for d, v in sorted(daily_all.items()) if d >= cutoff and v > 0}

    payload = {
        "schema_version": 1,
        "unit": "tokens",
        "timezone": tz_name,
        "synced_at": now_utc.isoformat().replace("+00:00", "Z"),
        "daily": daily_filtered,
    }
    payload_bytes = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")

    total_tokens = sum(daily_filtered.values())
    date_span = f"{next(iter(daily_filtered))} .. {next(reversed(daily_filtered))}" if daily_filtered else "none"
    print(
        f"Antigravity scan: {stats['scanned']} scanned, {stats['cached']} cached, {stats['errors']} errors | "
        f"{stats['unique_calls']} calls | {len(daily_filtered)} active days ({date_span}) | "
        f"{total_tokens:,} tokens"
    )

    if args.dry_run:
        print("Dry-run mode: skipped writing output and SSH upload.")
        return 0

    save_state(state_file, tz_name, next_files)

    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(payload_bytes)
        print(f"Wrote local snapshot: {out_path} ({len(payload_bytes)} bytes)")

    if ssh_target:
        upload_via_ssh(
            payload_bytes,
            ssh_target,
            remote_path,
            ssh_key=ssh_key,
            host_key_alias=host_key_alias,
        )
        print(f"Uploaded to {ssh_target}:{remote_path} ({len(payload_bytes)} bytes)")
    elif out_path is None:
        print("No --ssh-target or --out configured; state updated locally only.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
