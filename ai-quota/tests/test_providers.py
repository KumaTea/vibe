import asyncio
import json
import sqlite3
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest

from backend.providers import chatgpt, gemini, gemini_usage, workbuddy
from backend.providers.common import SignInRequired, cli


NOW = datetime(2026, 12, 8, 3, 35, 26, tzinfo=UTC)


def test_codex_stdio_handshake_normalization_and_cleanup(monkeypatch):
    script = """
import json
import sys

def read():
    return json.loads(sys.stdin.readline())

def send(req, result):
    print(json.dumps({"method": "diagnostic/notice", "params": {"account": "private"}}), flush=True)
    print(json.dumps({"id": req["id"], "result": result}), flush=True)

req = read()
assert req["method"] == "initialize" and "clientInfo" in req["params"]
send(req, {})
assert read() == {"method": "initialized"}
req = read()
assert req["method"] == "account/read" and req["params"] == {"refreshToken": False}
send(req, {"account": {"planType": "plus"}})
req = read()
assert req["method"] == "account/rateLimits/read"
send(req, {"rateLimits": {"planType": "plus"}, "rateLimitsByLimitId": {
    "codex": {"planType": "pro", "primary": {"windowDurationMins": 10080, "usedPercent": 120, "resetsAt": 1797063459},
              "secondary": {"windowDurationMins": 300, "usedPercent": 6.1, "resetsAt": 1796718780}}}})
sys.stdin.read()
"""
    opened = []

    @asynccontextmanager
    async def fixture_cli(*command):
        assert command == ("codex", "app-server", "--listen", "stdio://")
        async with cli(sys.executable, "-u", "-c", script) as process:
            opened.append(process)
            yield process

    monkeypatch.setattr(chatgpt, "cli", fixture_cli)
    snapshot = asyncio.run(chatgpt.fetch())
    assert snapshot.plan_name == "Pro"
    assert [record.id for record in snapshot.windows] == ["5h", "weekly"]
    five, weekly = snapshot.windows
    assert five.remaining_pct == 93.9 and five.used_pct == 6.1
    assert five.reset_at == "2026-12-08T08:33:00Z"
    assert weekly.remaining_pct == 0 and weekly.used_pct == 100
    assert opened[0].returncode is not None


def test_cli_cleanup_on_timeout():
    opened = []

    async def run():
        async with cli(sys.executable, "-c", "import time; time.sleep(60)") as process:
            opened.append(process)
            async with asyncio.timeout(.05):
                await process.stdout.readline()

    with pytest.raises(TimeoutError):
        asyncio.run(run())
    assert opened[0].returncode is not None


@pytest.mark.parametrize("source", ["swr_cli", "manual_local"])
def test_gemini_raw_filters_and_epoch(config, tmp_path, monkeypatch, source):
    payload = {"status": "SUCCESS", "num_turns": 0, "command": {"data": {"groups": [
        {"name": "Claude and GPT models", "buckets": [{"id": "gemini-5h", "remaining_fraction": 0}]},
        {"name": "Gemini Models", "buckets": [
            {"id": "gemini-weekly", "remaining_fraction": .6159532070159912, "reset_time": "1970-01-01T00:00:00Z"},
            {"id": "3p-weekly", "window": "weekly", "remaining_fraction": 0},
            {"id": "gemini-5h", "remaining_fraction": .8066452145576477, "reset_time": "invalid"},
        ]},
    ]}}}
    gemini_config = config.providers.gemini
    gemini_config.snapshot_source = source
    gemini_config.manual_snapshot_path = tmp_path / "gemini.json"
    gemini_config.manual_snapshot_path.write_text(json.dumps(payload), encoding="utf-8")

    @asynccontextmanager
    async def fixture_cli(*command):
        assert source == "swr_cli"
        assert command == ("agy", "usage", "--json")
        async with cli(sys.executable, "-c", "import sys; print(sys.argv[1])", json.dumps(payload)) as process:
            yield process

    monkeypatch.setattr(gemini, "cli", fixture_cli)
    snapshot = asyncio.run(gemini.fetch(gemini_config))
    assert [item.id for item in snapshot.windows] == ["5h", "weekly"]
    assert snapshot.windows[0].remaining_pct == pytest.approx(80.66452145576477)
    assert snapshot.windows[1].remaining_pct == pytest.approx(61.59532070159912)
    assert all(window.reset_at is None for window in snapshot.windows)
    with pytest.raises(ValueError):
        gemini.normalize({**payload, "num_turns": 1})


def test_gemini_normalized_manual(config, tmp_path):
    settings = config.providers.gemini
    settings.snapshot_source = "manual_local"
    settings.manual_snapshot_path = tmp_path / "gemini.json"
    settings.manual_snapshot_path.write_text(json.dumps({"windows": [
        {"id": "weekly", "remaining_pct": 80, "reset_at": "2026-12-09T08:00:00+08:00"},
    ]}), encoding="utf-8")
    (window,) = asyncio.run(gemini.fetch(settings)).windows
    assert window.reset_at == "2026-12-09T00:00:00Z"


def test_workbuddy_auth_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    path = workbuddy.auth_path()
    assert path == tmp_path / workbuddy.AUTH_FILE
    path.parent.mkdir(parents=True)
    data = {"auth": {"accessToken": "example-token", "domain": workbuddy.BASE}, "account": {"uid": 12345}}
    path.write_text(json.dumps(data), encoding="utf-8")
    assert workbuddy.billing_headers(path)["Authorization"] == "Bearer example-token"
    assert workbuddy.billing_headers(path)["X-User-Id"] == "12345"
    for container, key, bad in [("auth", "accessToken", "bad\r\nheader"), ("auth", "domain", "other.invalid"),
                                ("account", "uid", "bad uid"), ("account", "uid", None)]:
        malformed = {part: dict(values) for part, values in data.items()}
        malformed[container][key] = bad
        path.write_text(json.dumps(malformed), encoding="utf-8")
        with pytest.raises(SignInRequired):
            workbuddy.billing_headers(path)


def http_billing(route):
    def handle(request):
        assert request.url.host == "www.workbuddy.cn" and request.method == "POST"
        return httpx.Response(200, json={"code": 0, "data": route(request.url.path.rsplit("/", 1)[1],
                                                                json.loads(request.content))})

    return httpx.AsyncClient(base_url=workbuddy.BASE, transport=httpx.MockTransport(handle))


@pytest.mark.parametrize("incomplete", [False, True])
def test_workbuddy_balance_lists_both_kinds_and_ties(config, monkeypatch, incomplete):
    monkeypatch.setattr(workbuddy, "PAGE_SIZE", 2)
    base = dict(Kind="plan_base", CapacityUnit="credits", CycleTotalCapacity="500",
                CycleRemainCapacity="490", CycleUsedCapacity="10", TotalCount=1)
    benefit = dict(Kind="benefit", CapacityUnit="credits", CycleTotalCapacity="90",
                   CycleRemainCapacity="31.13", CycleUsedCapacity="58.87", TotalCount=3)
    packages = [{**group, "PackageCode": code} for code, group in [("basic", base), ("grant", benefit)]]
    for pkg in packages:
        del pkg["Kind"]
    summary = dict(TotalCredits="521.13", CreditGroups=[base, benefit], Packages=packages,
                   SubscriptionPackageName="体验版")
    free_rows = [
        dict(PackageCode="basic", CycleStartTime="2026-12-03 00:00:00", CycleEndTime="2027-01-02 23:59:59"),
        dict(PackageCode="grant", CycleEndTime="2026-12-14 00:12:21", CycleCapacityRemainPrecise="30.01"),
        dict(PackageCode="grant", CycleEndTime="2026-12-14 00:12:21", CycleCapacityRemainPrecise="1.12"),
        dict(PackageCode="grant", CycleEndTime="2026-12-12 00:00:00", CycleCapacityRemainPrecise="0"),
    ]
    calls = []

    def route(endpoint, body):
        calls.append((endpoint, body))
        if endpoint.endswith("summary"):
            assert body == {}
            return summary
        assert body["PackageCodes"] == ["basic", "grant"] and body["Status"] == [0, 3]
        if endpoint.endswith("paid-packages"):
            return {"TotalCount": 0, "Accounts": []}
        offset = (body["PageNumber"] - 1) * 2
        return {"TotalCount": 4, "Accounts": [] if offset and incomplete else free_rows[offset:offset + 2]}

    async def run():
        async with http_billing(route) as client:
            return await workbuddy.balance(workbuddy.Billing(client), config.providers.workbuddy, NOW)

    result = asyncio.run(run())
    assert result.total_remaining_credits == Decimal("521.13") and result.plan_name == "体验版"
    assert result.bonus_credits.grant_count == 3
    assert [body["PageNumber"] for endpoint, body in calls if endpoint.endswith("free-packages")] == [1, 2]
    if incomplete:
        assert result.base_monthly.reset_source == "config"
        assert result.base_monthly.reset_at == "2026-12-31T16:00:00Z"
        assert result.bonus_credits.active_grant_count is result.bonus_credits.nearest_expiry is None
        assert result.bonus_credits.nearest_expiry_credits is None
    else:
        assert calls[-1][0].endswith("paid-packages")
        assert result.base_monthly.reset_source == "api"
        assert result.base_monthly.cycle_start_at == "2026-12-02T16:00:00Z"
        assert result.base_monthly.reset_at == "2027-01-02T16:00:00Z"
        assert result.bonus_credits.active_grant_count == 2
        assert result.bonus_credits.nearest_expiry == "2026-12-13T16:12:22Z"
        assert result.bonus_credits.nearest_expiry_credits == Decimal("31.13")


@pytest.mark.parametrize("duplicate", [False, True])
def test_workbuddy_ledger_exact_bounds_cap_and_dedup(monkeypatch, duplicate):
    monkeypatch.setattr(workbuddy, "PAGE_SIZE", 2)
    start = NOW - timedelta(days=7)
    seen = []

    def route(endpoint, body):
        assert endpoint == "get-user-request-usage"
        seen.append(body)
        if len(seen) == 1:
            assert body == {"startTime": "2026-12-01 11:35:26", "endTime": "2026-12-08 11:35:25",
                            "pageNum": 1, "pageSize": 2}
            return {"total": 3000, "data": []}
        if body["startTime"] == seen[0]["startTime"]:
            indices = [1, 2] if body["pageNum"] == 1 else [2 if duplicate else 3]
            return {"total": 3, "data": [
                {"requestId": str(i), "requestTime": "time", "credit": "0.01000001",
                 "accountId": "private", "prompt": "private input"} for i in indices
            ]}
        assert workbuddy.billing_date(body["startTime"]) - workbuddy.billing_date(seen[1]["endTime"]) == timedelta(seconds=1)
        assert body["endTime"] == seen[0]["endTime"]
        return {"total": 0, "data": []}

    async def run():
        async with http_billing(route) as client:
            return await workbuddy.ledger(workbuddy.Billing(client), NOW)

    if duplicate:
        with pytest.raises(ValueError, match="repeated"):
            asyncio.run(run())
    else:
        result = asyncio.run(run())
        assert result.total_credits == Decimal("0.03000003")
        assert result.window_start_at == start.isoformat().replace("+00:00", "Z")
        assert result.window_end_at == "2026-12-08T03:35:26Z"
        assert set(result.model_dump()) == {"total_credits", "window_start_at", "window_end_at"}


def test_codex_fetch_usage_normalizes_and_strips_private(monkeypatch):
    script = """
import json
import sys

def read():
    return json.loads(sys.stdin.readline())

def send(req, result):
    print(json.dumps({"id": req["id"], "result": result}), flush=True)

send(read(), {})
assert read() == {"method": "initialized"}
req = read()
assert req["method"] == "account/read"
send(req, {"account": {"planType": "plus"}})
req = read()
assert req["method"] == "account/usage/read"
send(req, {
    "summary": {
        "lifetimeTokens": 123456,
        "peakDailyTokens": 99999,
        "currentStreakDays": 3,
        "longestStreakDays": 7,
    },
    "dailyUsageBuckets": [
        {"startDate": "2026-12-07", "tokens": 1000},
        {"startDate": "2026-12-08", "tokens": 2500},
        {"startDate": "2026-12-06", "tokens": 0},
        {"startDate": "bad-date", "tokens": 500},
    ],
    "threadUsage": {"threadId": "private-thread", "groups": []},
})
sys.stdin.read()
"""

    @asynccontextmanager
    async def fixture_cli(*command):
        assert command == ("codex", "app-server", "--listen", "stdio://")
        async with cli(sys.executable, "-u", "-c", script) as process:
            yield process

    monkeypatch.setattr(chatgpt, "cli", fixture_cli)
    snapshot = asyncio.run(chatgpt.fetch_usage())
    assert snapshot.unit == "tokens"
    assert snapshot.daily == {"2026-12-07": 1000.0, "2026-12-08": 2500.0}
    assert snapshot.summary.lifetime_total == 123456.0
    assert snapshot.summary.current_streak_days == 3


def test_workbuddy_daily_ledger_chunking_and_incremental():
    calls = []

    def route(endpoint, body):
        assert endpoint == "get-user-request-usage"
        calls.append((body["startTime"], body["endTime"]))
        if body["startTime"].startswith("2026-12-07"):
            return {"total": 2, "data": [
                {"requestId": "r1", "requestTime": "2026-12-07 10:00:00", "credit": "12.5"},
                {"requestId": "r2", "requestTime": "2026-12-08 09:00:00", "credit": "3.25"},
            ]}
        if body["startTime"].startswith("2026-11-09"):
            return {"total": 1, "data": [
                {"requestId": "r0", "requestTime": "2026-11-10 12:00:00", "credit": "7.5"},
            ]}
        return {"total": 0, "data": []}

    async def run():
        async with http_billing(route) as client:
            billing = workbuddy.Billing(client)
            first = await workbuddy.daily_ledger(billing, NOW, days=90)
            first_chunks = len(calls)
            calls.clear()
            second = await workbuddy.daily_ledger(
                billing, NOW + timedelta(days=1), existing=first, existing_fetched_at=NOW, days=90,
            )
            return first, first_chunks, second, len(calls)

    first, first_chunks, second, second_chunks = asyncio.run(run())
    assert first_chunks == 3  # 90 days split into 3 <=30d chunks
    assert first.daily == {"2026-11-10": 7.5}
    assert first.coverage_start == "2026-09-10"
    assert second_chunks == 1  # incremental fetch only queries recent 2 days
    assert second.daily["2026-11-10"] == 7.5
    assert second.daily["2026-12-07"] == 12.5
    assert second.daily["2026-12-08"] == 3.25


def _pb_varint(val: int) -> bytes:
    out = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _pb_len(field_num: int, payload: bytes) -> bytes:
    return _pb_varint((field_num << 3) | 2) + _pb_varint(len(payload)) + payload


def _pb_int(field_num: int, value: int) -> bytes:
    return _pb_varint((field_num << 3) | 0) + _pb_varint(value)


def _make_step_meta(unix_sec: int, uncached_in: int, cache_read: int, output_tok: int, rid: str) -> bytes:
    ts = _pb_int(1, unix_sec)
    usage = (
        _pb_int(1, 1532)
        + _pb_int(2, uncached_in)
        + _pb_int(3, output_tok)
        + (_pb_int(5, cache_read) if cache_read else b"")
        + _pb_len(7, rid.encode("utf-8"))
    )
    return _pb_len(1, ts) + _pb_len(9, usage)


def test_gemini_local_db_scanner_dedup_and_incremental(tmp_path):
    conv_dir = tmp_path / "conversations"
    conv_dir.mkdir()
    db_path = conv_dir / "conv1.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE steps (idx INTEGER PRIMARY KEY, metadata BLOB)")
    # 2026-12-08T10:00:00+08:00 = 2026-12-08T02:00:00Z
    ts1 = int(datetime(2026, 12, 8, 2, 0, 0, tzinfo=UTC).timestamp())
    # Two unique calls + one duplicate response_id
    conn.execute("INSERT INTO steps VALUES (0, ?)", (_make_step_meta(ts1, 1000, 0, 200, "rid-1"),))
    conn.execute("INSERT INTO steps VALUES (1, ?)", (_make_step_meta(ts1 + 60, 500, 1200, 300, "rid-2"),))
    conn.execute("INSERT INTO steps VALUES (2, ?)", (_make_step_meta(ts1 + 60, 500, 1200, 300, "rid-2"),))
    conn.commit()
    conn.close()

    daily1, cache1, stats1 = gemini_usage.scan_conversations_dir(conv_dir, "Asia/Shanghai")
    assert daily1 == {"2026-12-08": (1000 + 200) + (500 + 1200 + 300)}
    assert stats1 == {"scanned_dbs": 1, "cached_dbs": 0, "error_dbs": 0, "unique_calls": 2}

    # Incremental second run skips unchanged DB
    daily2, _, stats2 = gemini_usage.scan_conversations_dir(conv_dir, "Asia/Shanghai", file_cache=cache1)
    assert daily2 == daily1
    assert stats2["scanned_dbs"] == 0 and stats2["cached_dbs"] == 1
