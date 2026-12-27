import asyncio
import json
import logging
import os
import re
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from backend.config import WorkBuddyConfig
from backend.models import (
    BalanceSnapshot, BonusCredits, DailyUsageSnapshot, LedgerSnapshot, MonthlyBase,
    WORKBUDDY_PLANS, parse_calendar_date, utc_string,
)
from backend.providers.common import SignInRequired, read_json_bytes


LOGGER = logging.getLogger(__name__)
BASE = "https://www.workbuddy.cn"
LOGIN_DOMAINS = frozenset({
    "www.workbuddy.cn", "www.codebuddy.cn", "copilot.tencent.com",
    BASE, "https://www.codebuddy.cn", "https://copilot.tencent.com",
})
BILLING_TIME = timezone(timedelta(hours=8))
SECOND = timedelta(seconds=1)
PAGE_SIZE = 100
LEDGER_CAP = 3000
AUTH_FILE = Path("CodeBuddyExtension/Data/Public/auth/Tencent-Cloud.coding-copilot.info")


def auth_path() -> Path:
    if os.environ.get("XDG_DATA_HOME"):
        return Path(os.environ["XDG_DATA_HOME"]) / AUTH_FILE
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / AUTH_FILE
    return Path.home() / ".local/share" / AUTH_FILE


def billing_headers(path: Path) -> dict[str, str]:
    try:
        login = json.loads(read_json_bytes(path))
        auth = login["auth"]
        token = auth["accessToken"]
        raw_uid = login["account"]["uid"]
        uid = str(raw_uid)
        if (
            not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token)
            or type(raw_uid) not in (str, int) or not re.fullmatch(r"[A-Za-z0-9_-]+", uid)
            or auth.get("domain") not in LOGIN_DOMAINS
        ):
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise SignInRequired from None
    return {
        "Authorization": "Bearer " + token, "X-User-Id": uid, "X-Client-Platform": "web",
        "Content-Type": "application/json", "Accept": "application/json", "Origin": BASE,
        "Referer": BASE + "/profile/plans-usage", "User-Agent": "Mozilla/5.0",
    }


class Billing:
    def __init__(self, client: httpx.AsyncClient, *, pace_seconds: float = 0.0):
        self.client = client
        self.pace_seconds = pace_seconds
        self._requests = 0

    async def post(self, endpoint: str, body: dict) -> dict:
        if self.pace_seconds > 0 and self._requests > 0:
            await asyncio.sleep(self.pace_seconds)
        self._requests += 1
        for attempt in range(4):
            async with self.client.stream("POST", "/billing/meter/" + endpoint, json=body) as response:
                if response.status_code in (401, 403):
                    raise SignInRequired
                if response.status_code == 429 and attempt < 3:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                if response.status_code != 200:
                    raise ValueError("Billing request failed")
                raw = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    raw.extend(chunk)
                    if len(raw) > 8 * 1024 * 1024:
                        raise ValueError("Billing response exceeds size limit")
            result = json.loads(raw, parse_float=Decimal)
            if type(result["code"]) is not int or result["code"] != 0 or not isinstance(result["data"], dict):
                raise ValueError("Invalid billing response")
            return result["data"]
        raise ValueError("Billing request failed")


def billing_client(headers: dict) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=BASE, headers=headers, timeout=12, follow_redirects=False, trust_env=False)


def amount(raw: object, *, allow_negative: bool = False) -> Decimal:
    value = Decimal(str(raw))
    if not value.is_finite() or (value < 0 and not allow_negative):
        raise ValueError("Invalid credit amount")
    return value


def count(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Invalid billing count")
    return value


def billing_date(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BILLING_TIME)


def calendar_month(now: datetime, zone: str) -> tuple[datetime, datetime]:
    start = now.astimezone(ZoneInfo(zone)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end


def group_amounts(group: dict) -> tuple[Decimal, Decimal, Decimal]:
    return tuple(amount(group[key]) for key in ("CycleTotalCapacity", "CycleRemainCapacity", "CycleUsedCapacity"))


def package_codes(summary: dict, groups: dict[str, dict]) -> tuple[dict[str, str], list[str]]:
    codes = {}
    all_codes = set()
    for row in [*groups.values(), *summary.get("Packages", [])]:
        code = row.get("PackageCode")
        if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", code):
            continue
        all_codes.add(code)
        kind = row.get("Kind")
        if kind not in groups and row.get("CapacityUnit") == "credits":
            matches = [name for name, group in groups.items() if group_amounts(row) == group_amounts(group)]
            kind = matches[0] if len(matches) == 1 else None
        if kind in groups:
            if code in codes and codes[code] != kind:
                raise ValueError("Ambiguous billing package")
            codes[code] = kind
    return codes, sorted(all_codes)


async def package_rows(billing: Billing, endpoint: str, codes: list[str]) -> list[dict]:
    rows = []
    page = 1
    total = None
    while True:
        data = await billing.post(endpoint, {
            "PageNumber": page, "PageSize": PAGE_SIZE, "PackageCodes": codes, "Status": [0, 3],
        })
        reported = count(data["TotalCount"])
        total = reported if total is None else total
        batch = data["Accounts"]
        if reported != total or not isinstance(batch, list) or len(batch) != min(PAGE_SIZE, total - len(rows)):
            raise ValueError("Incomplete billing package listing")
        rows.extend(batch)
        if len(rows) == total:
            return rows
        page += 1


async def package_details(billing: Billing, summary: dict, groups: dict[str, dict], now: datetime) -> tuple:
    by_code, codes = package_codes(summary, groups)
    hits = {"plan_base": [], "benefit": []}
    paid_base = []
    seen = set()
    for payment in ("free", "paid"):
        rows = await package_rows(billing, f"get-user-resource-{payment}-packages", codes) if codes else []
        for row in rows:
            code = row["PackageCode"]
            kind = by_code.get(code, row.get("Kind"))
            if kind not in hits:
                continue
            # Check repeated records without copying account identities to a snapshot.
            row_key = json.dumps(row, sort_keys=True, default=str)
            if row_key in seen:
                raise ValueError("Repeated billing package")
            seen.add(row_key)
            hits[kind].append(row)
            if payment == "paid" and kind == "plan_base":
                paid_base.append(row)
    for kind, rows in hits.items():
        if len(rows) != count(groups.get(kind, {}).get("TotalCount", 0)):
            raise ValueError("Billing package counts disagree with summary")
    base_cycles = []
    for row in paid_base or hits["plan_base"]:
        start = billing_date(row["CycleStartTime"])
        end = billing_date(row["CycleEndTime"]) + SECOND
        if end <= start:
            raise ValueError("Invalid billing cycle")
        base_cycles.append((start, end))
    base_cycle = min(base_cycles, key=lambda cycle: (not (cycle[0] <= now < cycle[1]), cycle[1]), default=None)
    grants = []
    for row in hits["benefit"]:
        remaining = amount(row["CycleCapacityRemainPrecise"])
        if remaining > 0:
            grants.append((billing_date(row["CycleEndTime"]) + SECOND, remaining))
    expiry = min((end for end, _ in grants), default=None)
    at_expiry = sum((credit for end, credit in grants if end == expiry), Decimal(0)) if expiry else None
    return base_cycle, (len(grants), utc_string(expiry), at_expiry)


async def balance(billing: Billing, config: WorkBuddyConfig, now: datetime) -> BalanceSnapshot:
    summary = await billing.post("get-user-resource-summary", {})
    groups = {row["Kind"]: row for row in summary["CreditGroups"] if row["CapacityUnit"] == "credits"}
    if not groups:
        raise ValueError("Missing billing credit groups")
    base_group, bonus_group = groups.get("plan_base"), groups.get("benefit")
    try:
        async with asyncio.timeout(18):
            cycle, bonus_details = await package_details(billing, summary, groups, now)
        listing_failed = False
    except Exception:
        LOGGER.warning("WorkBuddy package details unavailable")
        cycle, bonus_details = None, (None, None, None)
        listing_failed = True
    source = "api" if cycle else "unknown"
    if listing_failed and base_group and config.base_reset_fallback == "calendar_month":
        cycle, source = calendar_month(now, config.cycle_timezone), "config"
    start, end = cycle if cycle is not None else (None, None)
    base = bonus = None
    if base_group is not None:
        quota, remaining, used = group_amounts(base_group)
        base = MonthlyBase(quota=quota, remaining=remaining, used=used, cycle_start_at=utc_string(start),
                           reset_at=utc_string(end), reset_source=source)
    if bonus_group is not None:
        _, remaining, used = group_amounts(bonus_group)
        active, expiry, credit = bonus_details
        bonus = BonusCredits(remaining=remaining, used=used, grant_count=count(bonus_group["TotalCount"]),
                             active_grant_count=active, nearest_expiry=expiry, nearest_expiry_credits=credit)
    plan = summary.get("SubscriptionPackageName")
    return BalanceSnapshot(total_remaining_credits=amount(summary["TotalCredits"]), base_monthly=base,
                           bonus_credits=bonus, plan_name=plan if isinstance(plan, str) and plan in WORKBUDDY_PLANS else None)


async def ledger_range(billing: Billing, start: datetime, end: datetime, seen: set) -> Decimal:
    async def page(number: int):
        data = await billing.post("get-user-request-usage", {
            "startTime": start.strftime("%Y-%m-%d %H:%M:%S"),
            "endTime": end.strftime("%Y-%m-%d %H:%M:%S"),
            "pageNum": number, "pageSize": PAGE_SIZE,
        })
        return count(data["total"]), data["data"]

    total, rows = await page(1)
    if total >= LEDGER_CAP:
        if start == end:
            raise ValueError("Billing ledger exceeds single-second limit")
        middle = start + ((end - start) // SECOND // 2) * SECOND
        return await ledger_range(billing, start, middle, seen) + await ledger_range(billing, middle + SECOND, end, seen)

    credits = Decimal(0)
    for offset in range(0, max(1, total), PAGE_SIZE):
        if offset:
            reported, rows = await page(offset // PAGE_SIZE + 1)
            if reported != total:
                raise ValueError("Billing ledger totals changed")
        if not isinstance(rows, list) or len(rows) != min(total - offset, PAGE_SIZE):
            raise ValueError("Incomplete billing ledger page")
        for row in rows:
            key = (row["requestId"], row["requestTime"])
            if not all(isinstance(value, str) and value for value in key) or key in seen:
                raise ValueError("Billing ledger records missing or repeated")
            seen.add(key)
            credits += amount(row["credit"], allow_negative=True)
    return credits


async def ledger(billing: Billing, now: datetime) -> LedgerSnapshot:
    end = now.astimezone(BILLING_TIME).replace(microsecond=0)
    start = end - timedelta(days=7)
    credits = await ledger_range(billing, start, end - SECOND, set())
    return LedgerSnapshot(total_credits=credits, window_start_at=utc_string(start), window_end_at=utc_string(end))


async def daily_ledger_range(
    billing: Billing, start: datetime, end: datetime, seen: set, totals: dict[str, Decimal],
) -> None:
    async def page(number: int):
        data = await billing.post("get-user-request-usage", {
            "startTime": start.strftime("%Y-%m-%d %H:%M:%S"),
            "endTime": end.strftime("%Y-%m-%d %H:%M:%S"),
            "pageNum": number, "pageSize": PAGE_SIZE,
        })
        return count(data["total"]), data["data"]

    total, rows = await page(1)
    if total >= LEDGER_CAP:
        if start == end:
            raise ValueError("Billing ledger exceeds single-second limit")
        middle = start + ((end - start) // SECOND // 2) * SECOND
        await daily_ledger_range(billing, start, middle, seen, totals)
        await daily_ledger_range(billing, middle + SECOND, end, seen, totals)
        return

    for offset in range(0, max(1, total), PAGE_SIZE):
        if offset:
            reported, rows = await page(offset // PAGE_SIZE + 1)
            if reported != total:
                raise ValueError("Billing ledger totals changed")
        if not isinstance(rows, list) or len(rows) != min(total - offset, PAGE_SIZE):
            raise ValueError("Incomplete billing ledger page")
        for row in rows:
            req_id, req_time = row.get("requestId"), row.get("requestTime")
            key = (req_id, req_time)
            if not all(isinstance(value, str) and value for value in key) or key in seen:
                raise ValueError("Billing ledger records missing or repeated")
            seen.add(key)
            day = parse_calendar_date(req_time[:10])
            if day is None:
                raise ValueError("Invalid billing ledger timestamp")
            totals[day] = totals.get(day, Decimal(0)) + amount(row["credit"], allow_negative=True)


async def daily_ledger(
    billing: Billing,
    now: datetime,
    *,
    existing: DailyUsageSnapshot | None = None,
    existing_fetched_at: datetime | None = None,
    days: int = 90,
) -> DailyUsageSnapshot:
    now_local = now.astimezone(BILLING_TIME).replace(microsecond=0)
    today = now_local.date()
    window_start = today - timedelta(days=days - 1)
    fetch_start = window_start
    if (
        existing is not None
        and existing.coverage_start is not None
        and existing.coverage_start <= window_start.isoformat()
        and existing_fetched_at is not None
    ):
        last_local = existing_fetched_at.astimezone(BILLING_TIME).date()
        fetch_start = max(window_start, min(today, last_local - timedelta(days=1)))

    seen: set = set()
    fetched_totals: dict[str, Decimal] = {}
    cursor = fetch_start
    while cursor <= today:
        chunk_end = min(cursor + timedelta(days=29), today)
        start_dt = datetime(cursor.year, cursor.month, cursor.day, 0, 0, 0, tzinfo=BILLING_TIME)
        end_dt = (
            now_local
            if chunk_end == today
            else datetime(chunk_end.year, chunk_end.month, chunk_end.day, 23, 59, 59, tzinfo=BILLING_TIME)
        )
        await daily_ledger_range(billing, start_dt, end_dt, seen, fetched_totals)
        cursor = chunk_end + timedelta(days=1)

    window_start_s = window_start.isoformat()
    fetch_start_s = fetch_start.isoformat()
    today_s = today.isoformat()
    merged: dict[str, float] = {}
    if existing is not None:
        for day, val in existing.daily.items():
            if window_start_s <= day < fetch_start_s and val > 0:
                merged[day] = val
    for day, dec_val in fetched_totals.items():
        if window_start_s <= day <= today_s and dec_val > Decimal(0):
            merged[day] = float(dec_val)
    return DailyUsageSnapshot(unit="credits", daily=merged, coverage_start=window_start_s)


async def fetch_balance(config: WorkBuddyConfig) -> BalanceSnapshot:
    headers = await asyncio.to_thread(billing_headers, auth_path())
    now = datetime.now(UTC)
    async with asyncio.timeout(35), billing_client(headers) as client:
        return await balance(Billing(client), config, now)


async def fetch_usage() -> LedgerSnapshot:
    headers = await asyncio.to_thread(billing_headers, auth_path())
    now = datetime.now(UTC)
    async with asyncio.timeout(45), billing_client(headers) as client:
        return await ledger(Billing(client), now)


async def fetch_daily_usage(
    existing: DailyUsageSnapshot | None = None,
    existing_fetched_at: datetime | None = None,
    *,
    days: int = 365,
) -> DailyUsageSnapshot:
    headers = await asyncio.to_thread(billing_headers, auth_path())
    now = datetime.now(UTC)
    async with asyncio.timeout(120), billing_client(headers) as client:
        return await daily_ledger(
            Billing(client, pace_seconds=0.25),
            now,
            existing=existing,
            existing_fetched_at=existing_fetched_at,
            days=days,
        )
