import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from time import monotonic
from zoneinfo import ZoneInfo

from backend.cache import save_atomic
from backend.config import Settings
from backend.models import DailyUsageSnapshot, parse_timestamp, utc_string
from backend.providers import gemini_usage
from backend.providers.common import SIGN_IN, USAGE_UNAVAILABLE, SignInRequired, read_json_bytes


LOGGER = logging.getLogger(__name__)
USAGE_BACKOFF = (1800, 3600, 14400)
CARD_DAYS = 30
SUMMARY_DAYS = 365
GEMINI_UNSUPPORTED_TITLE = "暂不支持历史用量查询"
GEMINI_UNSUPPORTED_DESC = (
    "Antigravity 官方 CLI（/usage）仅返回当前剩余额度，暂未提供账号级每日 token 历史接口。"
)


@dataclass
class UsageSource:
    ttl: int
    unit: str
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    task: asyncio.Task | None = None
    fetching: bool = False
    ready_at: float = float("-inf")
    fetched_at: datetime | None = None
    expires_at: datetime | None = None
    failures: int = 0
    error: str | None = None
    snapshot: DailyUsageSnapshot | None = None

    @property
    def refreshing(self) -> bool:
        return self.fetching

    @property
    def busy(self) -> bool:
        return self.task is not None and not self.task.done()

    def stale(self, clock: float) -> bool:
        return self.snapshot is not None and (self.error is not None or clock >= self.ready_at or self.refreshing)

    def metadata(self, clock: float) -> dict:
        stale = self.stale(clock)
        status = "stale" if stale else "ok" if self.snapshot is not None else "error"
        return dict(
            status=status,
            stale=stale,
            fetched_at=utc_string(self.fetched_at),
            expires_at=utc_string(self.expires_at),
            refreshing=self.refreshing,
            error_message=self.error,
        )


class UsageCache:
    def __init__(self, settings: Settings, fetchers: dict, *, now=None, elapsed=monotonic):
        self.settings = settings
        self.fetchers = fetchers
        self.now = now if now is not None else lambda: datetime.now(UTC)
        self.elapsed = elapsed
        self.path = settings.cache.usage_disk_path
        self.ttls = settings.cache.usage_ttls.model_dump()
        self.sources = {
            "chatgpt": UsageSource(self.ttls["chatgpt"], "tokens"),
            "workbuddy": UsageSource(self.ttls["workbuddy"], "credits"),
        }
        self.disk_lock = asyncio.Lock()
        self._gemini_manual_sig: tuple[int, int] | None = None
        self._gemini_manual_daily: dict[str, float] | None = None
        self._gemini_manual_synced_at: datetime | None = None
        self._gemini_local_dir_mtime: int | None = None
        self._gemini_local_daily: dict[str, int] = {}
        self._gemini_local_file_cache: dict[str, dict] = {}
        self._gemini_local_scanned_at: datetime | None = None
        self._claude_archive_sig: tuple[int, int] | None = None
        self._claude_archive_daily: dict[str, float] | None = None

    def load(self) -> None:
        try:
            document = json.loads(read_json_bytes(self.path))
            records = document["providers"]
            written = parse_timestamp(document["generated_at"])
            if not isinstance(records, dict) or written is None:
                raise ValueError("Invalid usage cache envelope")
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError, KeyError):
            LOGGER.warning("Usage disk cache could not be loaded")
            return

        now = self.now()
        for key, source in self.sources.items():
            try:
                record = records.get(key)
                if not isinstance(record, dict):
                    continue
                fetched = parse_timestamp(record.get("fetched_at"))
                if fetched is None or fetched > now:
                    continue
                snapshot = DailyUsageSnapshot.model_validate({
                    "unit": source.unit,
                    "daily": record.get("daily", []),
                    "coverage_start": record.get("coverage_start"),
                    "summary": record.get("summary"),
                })
                expires = max(
                    fetched + timedelta(seconds=source.ttl),
                    parse_timestamp(record.get("expires_at")) or fetched,
                )
                error = record.get("error_message")
                source.snapshot, source.fetched_at, source.expires_at = snapshot, fetched, expires
                next_attempt = expires
                if error in (SIGN_IN, USAGE_UNAVAILABLE):
                    source.error = error
                    source.failures = 1
                    next_attempt = max(
                        expires,
                        min(written, now) + timedelta(seconds=max(source.ttl, USAGE_BACKOFF[-1])),
                    )
                source.ready_at = self.elapsed() + (next_attempt - now).total_seconds()
            except (ValueError, TypeError, KeyError, OverflowError):
                LOGGER.warning("Usage disk record ignored for %s", key)

    def usage(self) -> dict:
        now, elapsed = self.now(), self.elapsed()
        for key, source in self.sources.items():
            if elapsed >= source.ready_at and not source.busy:
                source.ready_at = elapsed + source.ttl
                source.fetching = True
                source.task = asyncio.create_task(self.refresh(key), name=f"usage:{key}")
        return self.view(now, elapsed)

    async def refresh(self, key: str) -> None:
        source = self.sources[key]
        async with source.lock:
            try:
                fetcher = self.fetchers[key]
                if key == "workbuddy":
                    value = await fetcher(source.snapshot, source.fetched_at)
                else:
                    value = await fetcher()
                if not isinstance(value, DailyUsageSnapshot) or value.unit != source.unit:
                    raise ValueError("Unexpected usage snapshot type")
            except Exception as error:
                source.failures += 1
                source.error = SIGN_IN if isinstance(error, SignInRequired) else USAGE_UNAVAILABLE
                delay = USAGE_BACKOFF[min(source.failures, len(USAGE_BACKOFF)) - 1]
                source.ready_at = self.elapsed() + delay
                LOGGER.warning("Usage refresh failed for %s: %s", key, source.error)
            else:
                source.fetched_at = self.now()
                source.expires_at = source.fetched_at + timedelta(seconds=source.ttl)
                source.ready_at = self.elapsed() + source.ttl
                source.snapshot, source.error, source.failures = value, None, 0
            source.fetching = False
            async with self.disk_lock:
                try:
                    await asyncio.to_thread(save_atomic, self.path, self.view(self.now(), self.elapsed(), disk=True))
                except (OSError, ValueError):
                    LOGGER.warning("Usage disk cache could not be written")

    async def close(self) -> None:
        tasks = [source.task for source in self.sources.values() if source.busy]
        if tasks:
            await asyncio.gather(*tasks)

    def _gemini_provider(self, now: datetime, start_date, end_date, tz_name: str) -> dict:
        gem_cfg = self.settings.providers.gemini
        manual_path = gem_cfg.usage_manual_path.expanduser()
        try:
            st = manual_path.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None

        if sig != self._gemini_manual_sig:
            self._gemini_manual_sig = sig
            if sig is not None:
                self._gemini_manual_daily, self._gemini_manual_synced_at = gemini_usage.load_manual_usage(manual_path)
            else:
                self._gemini_manual_daily, self._gemini_manual_synced_at = None, None

        local_dir = gem_cfg.usage_local_conversations_dir.expanduser() if gem_cfg.usage_local_conversations_dir else None
        if local_dir is not None:
            try:
                if local_dir.is_dir():
                    local_sig = tuple(
                        (p.name, st.st_mtime_ns, st.st_size)
                        for p in sorted(local_dir.glob("*.db"))
                        if (st := p.stat()) is not None
                    )
                else:
                    local_sig = None
            except OSError:
                local_sig = None
            if local_sig != self._gemini_local_dir_mtime:
                self._gemini_local_dir_mtime = local_sig
                if local_sig is not None:
                    daily_local, self._gemini_local_file_cache, _ = gemini_usage.scan_conversations_dir(
                        local_dir, tz_name, file_cache=self._gemini_local_file_cache,
                    )
                    self._gemini_local_daily = daily_local
                    self._gemini_local_scanned_at = now
                else:
                    self._gemini_local_daily = {}
                    self._gemini_local_scanned_at = None

        has_manual = self._gemini_manual_daily is not None
        has_local = bool(self._gemini_local_daily)
        if not has_manual and not has_local:
            return dict(
                id="gemini",
                name=gem_cfg.name,
                status="unsupported",
                unit="tokens",
                source="unsupported",
                fetched_at=None,
                expires_at=None,
                refreshing=False,
                stale=False,
                error_message=None,
                unsupported_title=GEMINI_UNSUPPORTED_TITLE,
                unsupported_description=GEMINI_UNSUPPORTED_DESC,
                daily=[],
            )

        merged = gemini_usage.merge_daily_totals(self._gemini_manual_daily, self._gemini_local_daily)
        snap = DailyUsageSnapshot(unit="tokens", daily=merged)
        fetched_at = self._gemini_manual_synced_at or self._gemini_local_scanned_at
        return dict(
            id="gemini",
            name=gem_cfg.name,
            status="ok",
            unit="tokens",
            source="local_sync",
            fetched_at=utc_string(fetched_at),
            expires_at=None,
            refreshing=False,
            stale=False,
            error_message=None,
            daily=snap.public_daily(start_date, end_date),
        )

    def _claude_provider(self, start_date, end_date) -> dict:
        claude_cfg = self.settings.providers.claude
        archive_path = claude_cfg.usage_archive_path.expanduser()
        try:
            st = archive_path.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            sig = None

        if sig != self._claude_archive_sig:
            self._claude_archive_sig = sig
            if sig is not None:
                self._claude_archive_daily, _ = gemini_usage.load_manual_usage(archive_path)
            else:
                self._claude_archive_daily = None

        daily_list = (
            DailyUsageSnapshot(unit="tokens", daily=self._claude_archive_daily).public_daily(start_date, end_date)
            if self._claude_archive_daily
            else []
        )
        return dict(
            id="claude",
            name=claude_cfg.name,
            status="banned",
            unit="tokens",
            fetched_at=None,
            expires_at=None,
            refreshing=False,
            stale=False,
            error_message=claude_cfg.error_title,
            error_title=claude_cfg.error_title,
            error_description=claude_cfg.error_description,
            daily=daily_list,
        )

    def view(self, now: datetime, elapsed: float, *, disk: bool = False) -> dict:
        tz_name = self.settings.providers.workbuddy.cycle_timezone
        end_date = now.astimezone(ZoneInfo(tz_name)).date()
        start_date = end_date - timedelta(days=SUMMARY_DAYS - 1)

        cg_src = self.sources["chatgpt"]
        wb_src = self.sources["workbuddy"]
        cg_snap = cg_src.snapshot
        wb_snap = wb_src.snapshot

        providers = {
            "chatgpt": dict(
                id="chatgpt",
                name=self.settings.providers.chatgpt.name,
                unit="tokens",
                **cg_src.metadata(elapsed),
                daily=cg_snap.public_daily(start_date, end_date) if cg_snap else [],
                summary=cg_snap.summary.model_dump() if cg_snap and cg_snap.summary else None,
            ),
            "gemini": self._gemini_provider(now, start_date, end_date, tz_name),
            "claude": self._claude_provider(start_date, end_date),
            "workbuddy": dict(
                id="workbuddy",
                name=self.settings.providers.workbuddy.name,
                unit="credits",
                **wb_src.metadata(elapsed),
                coverage_start=wb_snap.coverage_start if wb_snap else None,
                daily=wb_snap.public_daily(start_date, end_date) if wb_snap else [],
            ),
        }

        if disk:
            for provider in providers.values():
                provider["refreshing"] = False

        active = list(self.sources.values())
        next_ready = min((max(0, source.ready_at - elapsed) for source in active), default=None)
        return dict(
            generated_at=utc_string(now),
            window=dict(
                timezone=tz_name,
                end_date=end_date.isoformat(),
                card_days=CARD_DAYS,
                summary_days=SUMMARY_DAYS,
            ),
            cache=dict(
                refreshing=not disk and any(source.refreshing for source in active),
                ttls=self.ttls,
                next_refresh_at=(
                    utc_string(now + timedelta(seconds=next_ready)) if next_ready is not None else None
                ),
            ),
            providers=providers,
        )
