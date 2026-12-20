import asyncio
import json
import logging
import os
import tempfile
import calendar
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from time import monotonic
from zoneinfo import ZoneInfo

from backend.config import Settings
from backend.models import (
    CHATGPT_PLANS, WORKBUDDY_PLANS, BalanceSnapshot, LedgerSnapshot, WindowedSnapshot,
    numeric, parse_timestamp, utc_string,
)
from backend.providers import claude
from backend.providers.common import DISABLED, SIGN_IN, UNAVAILABLE, SignInRequired, read_json_bytes


LOGGER = logging.getLogger(__name__)
BACKOFF = (300, 900, 1800)
MODELS = {
    "chatgpt": WindowedSnapshot, "gemini": WindowedSnapshot,
    "workbuddy": BalanceSnapshot, "workbuddy_usage": LedgerSnapshot,
}


@dataclass
class Source:
    ttl: int
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    task: asyncio.Task | None = None
    fetching: bool = False
    ready_at: float = float("-inf")
    fetched_at: datetime | None = None
    expires_at: datetime | None = None
    failures: int = 0
    error: str | None = None
    snapshot: WindowedSnapshot | BalanceSnapshot | LedgerSnapshot | None = None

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
        return dict(status=status, stale=stale, fetched_at=utc_string(self.fetched_at),
                    expires_at=utc_string(self.expires_at), refreshing=self.refreshing, error_message=self.error)


def save_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(payload, file, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def resolve_renewal_date(anchor: date | None, cycle: str, now: datetime, tz_name: str) -> str | None:
    if anchor is None:
        return None
    if cycle != "monthly":
        return anchor.isoformat()
    today = now.astimezone(ZoneInfo(tz_name)).date()
    if anchor >= today:
        return anchor.isoformat()
    months_diff = (today.year - anchor.year) * 12 + (today.month - anchor.month)
    for step in (months_diff, months_diff + 1):
        total_months = (anchor.year * 12 + (anchor.month - 1)) + step
        year, month = divmod(total_months, 12)
        month += 1
        day = min(anchor.day, calendar.monthrange(year, month)[1])
        candidate = date(year, month, day)
        if candidate >= today:
            return candidate.isoformat()
    return anchor.isoformat()


class QuotaCache:
    def __init__(self, settings: Settings, fetchers: dict, *, now=None, elapsed=monotonic):
        self.settings = settings
        self.fetchers = fetchers
        self.now = now if now is not None else lambda: datetime.now(UTC)
        self.elapsed = elapsed
        self.path = settings.cache.disk_path
        self.ttls = settings.cache.ttls.model_dump()
        self.sources = {key: Source(ttl) for key, ttl in self.ttls.items()}
        self.enabled = set(self.sources)
        if settings.providers.gemini.snapshot_source == "disabled":
            self.enabled.remove("gemini")
            self.sources["gemini"].error = DISABLED
        self.disk_lock = asyncio.Lock()

    def load(self) -> None:
        try:
            document = json.loads(read_json_bytes(self.path))
            records = document["providers"]
            written = parse_timestamp(document["generated_at"])
            if not isinstance(records, dict) or written is None:
                raise ValueError("Invalid cache envelope")
        except FileNotFoundError:
            return
        except (OSError, ValueError, TypeError, KeyError):
            LOGGER.warning("Quota disk cache could not be loaded")
            return

        now = self.now()
        for key in self.enabled:
            try:
                record = records[key] if key != "workbuddy_usage" else records["workbuddy"]["usage_7d"]
                if record is None:
                    continue
                fetched = parse_timestamp(record["fetched_at"])
                if fetched is None or fetched > now:
                    continue
                if key in ("chatgpt", "gemini"):
                    record = {**record, "plan_name": record["subscription"]["plan_name"]}
                snapshot = MODELS[key].model_validate(record)
                expires = max(fetched + timedelta(seconds=self.ttls[key]),
                              parse_timestamp(record["expires_at"]) or fetched)
                error = record.get("error_message")
                source = self.sources[key]
                source.snapshot, source.fetched_at, source.expires_at = snapshot, fetched, expires
                next_attempt = expires
                if error in (SIGN_IN, UNAVAILABLE):
                    source.error = error
                    source.failures = 1
                    # Persisted files contain only public snapshot fields. When a
                    # failure is present, conservatively retain the maximum cooldown.
                    next_attempt = max(expires, min(written, now) + timedelta(seconds=max(source.ttl, BACKOFF[-1])))
                source.ready_at = self.elapsed() + (next_attempt - now).total_seconds()
            except (ValueError, TypeError, KeyError, OverflowError):
                LOGGER.warning("Quota disk record ignored for %s", key)

    def quota(self) -> dict:
        now, elapsed = self.now(), self.elapsed()
        # No await between checking eligibility and publishing the task handle.
        for key in self.enabled:
            source = self.sources[key]
            if elapsed >= source.ready_at and not source.busy:
                source.ready_at = elapsed + source.ttl
                source.fetching = True
                source.task = asyncio.create_task(self.refresh(key), name=f"quota:{key}")
        return self.view(now, elapsed)

    async def refresh(self, key: str) -> None:
        source = self.sources[key]
        async with source.lock:
            try:
                value = await self.fetchers[key]()
                if not isinstance(value, MODELS[key]):
                    raise ValueError("Unexpected snapshot type")
            except Exception as error:
                source.failures += 1
                source.error = SIGN_IN if isinstance(error, SignInRequired) else UNAVAILABLE
                delay = BACKOFF[min(source.failures, len(BACKOFF)) - 1]
                source.ready_at = self.elapsed() + max(delay, source.ttl)
                LOGGER.warning("Quota refresh failed for %s: %s", key, source.error)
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
                    LOGGER.warning("Quota disk cache could not be written")

    async def close(self) -> None:
        tasks = [source.task for source in self.sources.values() if source.busy]
        if tasks:
            await asyncio.gather(*tasks)

    def windowed(self, key: str, now: datetime, elapsed: float) -> dict:
        config = getattr(self.settings.providers, key)
        source = self.sources[key]
        snapshot = source.snapshot
        plan = config.plan_name
        if key == "chatgpt" and snapshot and snapshot.plan_name in CHATGPT_PLANS.values():
            plan = snapshot.plan_name
        renewal = resolve_renewal_date(
            config.renewal_date, config.renewal_cycle, now, self.settings.providers.workbuddy.cycle_timezone
        )
        return dict(
            id=key, name=config.name, **source.metadata(elapsed),
            subscription=dict(plan_name=plan, renewal_date=renewal,
                              renewal_source="config" if renewal else "unknown"),
            windows=[window.public(now) for window in snapshot.windows] if snapshot else [],
        )

    def workbuddy(self, now: datetime, elapsed: float) -> dict:
        balance, ledger = self.sources["workbuddy"], self.sources["workbuddy_usage"]
        snapshot, usage = balance.snapshot, ledger.snapshot
        total = snapshot.total_remaining_credits if snapshot else None
        plan = snapshot.plan_name if snapshot and snapshot.plan_name in WORKBUDDY_PLANS else None
        usage_record = None
        if usage:
            average = usage.total_credits / 7
            days = numeric(total / average) if total is not None and average > Decimal(0) else None
            usage_record = dict(total_credits=float(usage.total_credits), daily_avg_credits=float(average),
                                estimated_days_remaining=days, fetched_at=utc_string(ledger.fetched_at),
                                expires_at=utc_string(ledger.expires_at), stale=ledger.stale(elapsed),
                                window_start_at=usage.window_start_at, window_end_at=usage.window_end_at)
        return dict(
            id="workbuddy", name=self.settings.providers.workbuddy.name, **balance.metadata(elapsed),
            total_remaining_credits=float(total) if total is not None else None, plan_name=plan,
            base_monthly=snapshot.base_monthly.public(now) if snapshot and snapshot.base_monthly else None,
            bonus_credits=snapshot.bonus_credits.public() if snapshot and snapshot.bonus_credits else None,
            usage_7d=usage_record, usage_refreshing=ledger.refreshing,
        )

    def view(self, now: datetime, elapsed: float, *, disk: bool = False) -> dict:
        providers = dict(chatgpt=self.windowed("chatgpt", now, elapsed),
                         gemini=self.windowed("gemini", now, elapsed),
                         claude=claude.snapshot(self.settings.providers.claude),
                         workbuddy=self.workbuddy(now, elapsed))
        active = [self.sources[key] for key in self.enabled]
        if disk:
            for provider in providers.values():
                provider["refreshing"] = False
            providers["workbuddy"]["usage_refreshing"] = False
        next_ready = min((max(0, source.ready_at - elapsed) for source in active), default=None)
        return dict(
            generated_at=utc_string(now), providers=providers,
            cache=dict(refreshing=not disk and any(source.refreshing for source in active), ttls=self.ttls,
                       next_refresh_at=utc_string(now + timedelta(seconds=next_ready)) if next_ready is not None else None),
        )
