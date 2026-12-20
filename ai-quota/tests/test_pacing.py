from datetime import UTC, date, datetime, timedelta

import pytest

from backend.cache import resolve_renewal_date
from backend.models import MonthlyBase, pacing, utc_string


NOW = datetime(2026, 12, 8, 4, tzinfo=UTC)


@pytest.mark.parametrize("remaining,ratio,bar", [(30, .6, 60), (50, 1, 100), (80, 1.6, 100),
                                                (0, 0, 0), (100, 2, 100)])
def test_ready(remaining, ratio, bar):
    result = pacing(remaining, utc_string(NOW + timedelta(hours=2.5)), 18000, NOW)
    assert result == dict(state="ready", remaining_time_pct=50, ratio=ratio, bar_pct=bar)


@pytest.mark.parametrize("offset", [0, -1])
def test_resetting(offset):
    result = pacing(0, utc_string(NOW + timedelta(seconds=offset)), 18000, NOW)
    assert result == dict(state="resetting", remaining_time_pct=0, ratio=None, bar_pct=100)


@pytest.mark.parametrize("remaining,reset,window", [
    (None, "2026-12-08T06:00:00Z", 18000), (5, None, 18000), (5, "bogus", 18000),
    (5, "2026-12-08T06:00:00", 18000), (5, "2026-12-08T06:00:00Z", 0),
    (5, "2026-12-08T06:00:00Z", -1), (5, "2026-12-08T06:00:00Z", None),
    (float("nan"), "2026-12-08T06:00:00Z", 18000), (101, "2026-12-08T06:00:00Z", 18000),
])
def test_unavailable(remaining, reset, window):
    assert pacing(remaining, reset, window, NOW) == dict(
        state="unavailable", remaining_time_pct=None, ratio=None, bar_pct=None,
    )


def test_monthly_pacing_and_time_clamp():
    model = MonthlyBase(quota=500, remaining=100, used=400, reset_source="api",
                        cycle_start_at="2026-12-01T00:00:00Z", reset_at="2027-01-01T00:00:00Z")
    now = datetime(2026, 12, 16, 12, tzinfo=UTC)
    actual = model.public(now)
    assert actual["remaining_pct"] == 20
    assert actual["window_seconds"] == 31 * 86400
    assert actual["pacing"] == dict(state="ready", remaining_time_pct=50, ratio=.4, bar_pct=40)
    assert model.public(datetime(2026, 11, 1, tzinfo=UTC))["pacing"]["remaining_time_pct"] == 100
    assert model.model_copy(update={"quota": 0}).public(now)["pacing"]["state"] == "unavailable"


def test_monthly_renewal_rollover():
    now = datetime(2026, 12, 8, 8, tzinfo=UTC)  # 2026-12-08 16:00 Asia/Shanghai
    # Future anchor stays unchanged until it passes
    assert resolve_renewal_date(date(2027, 1, 5), "monthly", now, "Asia/Shanghai") == "2027-01-05"
    # Past anchor rolls forward to next upcoming monthly date
    assert resolve_renewal_date(date(2026, 11, 15), "monthly", now, "Asia/Shanghai") == "2026-12-15"
    # After Dec 15 rolls to Jan 15
    after = datetime(2026, 12, 16, 1, tzinfo=UTC)
    assert resolve_renewal_date(date(2026, 11, 15), "monthly", after, "Asia/Shanghai") == "2027-01-15"
    # Month-end clamping (Jan 31 -> Feb 28 in non-leap year)
    feb = datetime(2027, 2, 10, 1, tzinfo=UTC)
    assert resolve_renewal_date(date(2027, 1, 31), "monthly", feb, "Asia/Shanghai") == "2027-02-28"
    # Once mode never rolls
    assert resolve_renewal_date(date(2026, 11, 15), "once", now, "Asia/Shanghai") == "2026-11-15"
    assert resolve_renewal_date(None, "monthly", now, "Asia/Shanghai") is None
