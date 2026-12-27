import math
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator


WindowId = Literal["5h", "weekly"]
WINDOWS = {"5h": ("5 小时额度", 18000), "weekly": ("周额度", 604800)}
CHATGPT_PLANS = {"plus": "Plus", "pro": "Pro", "team": "Team", "enterprise": "Enterprise"}
# Verified/public tier labels. Unknown upstream labels may contain private data.
WORKBUDDY_PLANS = frozenset({"体验版", "标准版", "专业版", "旗舰版", "企业版",
                             "免费版", "Trial", "Free", "Standard", "Pro", "Enterprise"})


def utc_string(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z") if value is not None else None


def parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})", value
    ):
        return None
    try:
        return datetime.fromisoformat(value).astimezone(UTC)
    except (ValueError, OverflowError):
        return None


def numeric(value: object) -> float | None:
    if type(value) not in (int, float, Decimal):
        return None
    try:
        result = float(value)
    except (ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def clamp_percent(value: float) -> float:
    return min(100.0, max(0.0, value))


def pacing(remaining_pct: object, reset_at: object, window_seconds: object, now: datetime) -> dict:
    remaining = numeric(remaining_pct)
    reset = parse_timestamp(reset_at)
    if remaining is None or not 0 <= remaining <= 100 or reset is None or type(window_seconds) is not int or window_seconds <= 0:
        return dict(state="unavailable", remaining_time_pct=None, ratio=None, bar_pct=None)
    seconds = (reset - now).total_seconds()
    if seconds <= 0:
        return dict(state="resetting", remaining_time_pct=0, ratio=None, bar_pct=100)
    time_pct = 100 * min(1, seconds / window_seconds)
    ratio = remaining / time_pct
    return dict(state="ready", remaining_time_pct=time_pct, ratio=ratio, bar_pct=min(100, 100 * ratio))


def with_pacing(block: dict, now: datetime) -> dict:
    return {**block, "pacing": pacing(block["remaining_pct"], block["reset_at"], block["window_seconds"], now)}


def json_credit(value: Decimal) -> Decimal:
    if numeric(value) is None:
        raise ValueError("Credit outside JSON number range")
    return value


Credit = Annotated[Decimal, Field(ge=0, allow_inf_nan=False), AfterValidator(json_credit)]
Percent = Annotated[float, Field(ge=0, le=100, strict=True, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0, strict=True)]


class SnapshotModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Window(SnapshotModel):
    id: WindowId
    remaining_pct: Percent | None
    used_pct: Percent | None = None
    reset_at: str | None

    @field_validator("reset_at")
    @classmethod
    def valid_reset(cls, value: str | None) -> str | None:
        return utc_string(parse_timestamp(value))

    def public(self, now: datetime) -> dict:
        label, duration = WINDOWS[self.id]
        return with_pacing({
            **self.model_dump(), "label": label, "window_seconds": duration,
            "used_pct": self.used_pct if self.used_pct is not None or self.remaining_pct is None else 100 - self.remaining_pct,
        }, now)


class WindowedSnapshot(SnapshotModel):
    plan_name: str | None = None
    windows: list[Window]

    @field_validator("windows")
    @classmethod
    def ordered_windows(cls, values: list[Window]) -> list[Window]:
        by_id = {value.id: value for value in values}
        if not by_id or len(by_id) != len(values):
            raise ValueError("Missing or duplicate quota windows")
        return [by_id[key] for key in WINDOWS if key in by_id]


class MonthlyBase(SnapshotModel):
    quota: Credit
    remaining: Credit
    used: Credit
    cycle_start_at: str | None
    reset_at: str | None
    reset_source: Literal["api", "config", "unknown"]

    def public(self, now: datetime) -> dict:
        start = parse_timestamp(self.cycle_start_at)
        end = parse_timestamp(self.reset_at)
        duration = int((end - start).total_seconds()) if start and end and end > start else None
        remaining_pct = float(min(Decimal(100), 100 * self.remaining / self.quota)) if self.quota else None
        return with_pacing(dict(
            quota=float(self.quota), remaining=float(self.remaining), used=float(self.used),
            cycle_start_at=utc_string(start) if duration else None,
            reset_at=utc_string(end) if duration else None,
            reset_source=self.reset_source if duration else "unknown",
            window_seconds=duration, remaining_pct=remaining_pct,
            used_pct=float(min(Decimal(100), 100 * self.used / self.quota)) if self.quota else None,
        ), now)


class BonusCredits(SnapshotModel):
    remaining: Credit
    used: Credit
    grant_count: Count
    active_grant_count: Count | None
    nearest_expiry: str | None
    nearest_expiry_credits: Credit | None

    def public(self) -> dict:
        result = self.model_dump(exclude={"remaining", "used", "nearest_expiry_credits", "nearest_expiry"})
        expiry = utc_string(parse_timestamp(self.nearest_expiry))
        return dict(result, remaining=float(self.remaining), used=float(self.used), varying_expiry=True,
                    nearest_expiry=expiry, nearest_expiry_credits=(
                        float(self.nearest_expiry_credits) if expiry and self.nearest_expiry_credits is not None else None
                    ))


class BalanceSnapshot(SnapshotModel):
    total_remaining_credits: Credit
    plan_name: str | None = None
    base_monthly: MonthlyBase | None
    bonus_credits: BonusCredits | None


class LedgerSnapshot(SnapshotModel):
    total_credits: Credit
    window_start_at: str
    window_end_at: str

    @field_validator("window_start_at", "window_end_at")
    @classmethod
    def valid_bound(cls, value: str) -> str:
        timestamp = utc_string(parse_timestamp(value))
        if timestamp is None:
            raise ValueError("Invalid ledger bound")
        return timestamp


def parse_calendar_date(value: object) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


class UsageSummary(SnapshotModel):
    lifetime_total: float | None = None
    peak_daily: float | None = None
    current_streak_days: int | None = None
    longest_streak_days: int | None = None

    @field_validator("lifetime_total", "peak_daily")
    @classmethod
    def valid_float(cls, value: float | None) -> float | None:
        if value is None:
            return None
        num = numeric(value)
        if num is None or num < 0:
            raise ValueError("Invalid usage summary number")
        return num

    @field_validator("current_streak_days", "longest_streak_days")
    @classmethod
    def valid_streak(cls, value: int | None) -> int | None:
        if value is None:
            return None
        if type(value) is not int or value < 0:
            raise ValueError("Invalid streak count")
        return value


class DailyUsageSnapshot(SnapshotModel):
    unit: Literal["tokens", "credits"]
    daily: dict[str, float] = Field(default_factory=dict)
    coverage_start: str | None = None
    summary: UsageSummary | None = None

    @field_validator("coverage_start")
    @classmethod
    def valid_coverage_start(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = parse_calendar_date(value)
        if parsed is None:
            raise ValueError("Invalid coverage_start date")
        return parsed

    @field_validator("daily", mode="before")
    @classmethod
    def normalize_daily(cls, value: object) -> dict[str, float]:
        if isinstance(value, list):
            # Support loading persisted [{date, value}] arrays from disk cache
            mapping: dict[str, float] = {}
            for item in value:
                if not isinstance(item, dict):
                    raise ValueError("Invalid daily entry")
                day = parse_calendar_date(item.get("date"))
                num = numeric(item.get("value"))
                if day is None or num is None or num < 0:
                    raise ValueError("Invalid daily entry values")
                if num > 0:
                    mapping[day] = num
            return mapping
        if not isinstance(value, dict):
            raise ValueError("Invalid daily mapping")
        cleaned: dict[str, float] = {}
        for raw_day, raw_val in value.items():
            day = parse_calendar_date(raw_day)
            num = numeric(raw_val)
            if day is None or num is None or num < 0:
                raise ValueError("Invalid daily usage entry")
            if num > 0:
                cleaned[day] = num
        return cleaned

    def public_daily(self, start_date: date, end_date: date) -> list[dict]:
        start_s, end_s = start_date.isoformat(), end_date.isoformat()
        return [
            {"date": day, "value": round(val, 4) if self.unit == "credits" else int(round(val))}
            for day, val in sorted(self.daily.items())
            if start_s <= day <= end_s and val > 0
        ]
