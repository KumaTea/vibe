import asyncio
import json
import logging
import re
from collections import Counter
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from jsonschema import Draft202012Validator, FormatChecker

from backend.config import ConfigError, load_settings
from backend.main import create_app
from backend.models import (
    BalanceSnapshot, BonusCredits, DailyUsageSnapshot, LedgerSnapshot, MonthlyBase,
    UsageSummary, Window, WindowedSnapshot, utc_string,
)
from backend.providers import chatgpt, gemini, workbuddy
from backend.providers.common import DISABLED, SIGN_IN, UNAVAILABLE, USAGE_UNAVAILABLE, SignInRequired
from conftest import ROOT


SCHEMA = json.loads(re.search(r"```json\s+(.*?)\s+```", (ROOT / "plan/api-contract.md").read_text(encoding="utf-8"),
                             re.S).group(1))
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
SOURCES = ("chatgpt", "gemini", "workbuddy", "workbuddy_usage")


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 8, 4, tzinfo=UTC)
        self.elapsed = 0

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)
        self.elapsed += seconds


def snapshots(total_usage=28):
    windowed = WindowedSnapshot(windows=[Window(id="5h", remaining_pct=42, reset_at="2026-12-08T09:00:00Z")])
    return {
        "chatgpt": windowed, "gemini": windowed,
        "workbuddy": BalanceSnapshot(
            total_remaining_credits=120,
            base_monthly=MonthlyBase(quota=500, remaining=100, used=400, reset_source="api",
                                     cycle_start_at="2026-11-30T16:00:00Z", reset_at="2026-12-31T16:00:00Z"),
            bonus_credits=BonusCredits(remaining=20, used=0, grant_count=1, active_grant_count=1,
                                      nearest_expiry="2026-12-13T16:12:22Z", nearest_expiry_credits=20),
        ),
        "workbuddy_usage": LedgerSnapshot(total_credits=total_usage, window_start_at="2026-12-01T04:00:00Z",
                                          window_end_at="2026-12-08T04:00:00Z"),
    }


def make_app(config, clock, fetchers, dist=None, usage_fetchers=None):
    return create_app(config, now=lambda: clock.now, elapsed=lambda: clock.elapsed, fetchers=fetchers,
                      usage_fetchers=usage_fetchers, **({"dist": dist} if dist is not None else {}))


def fake_fetchers(values, calls, gate=None):
    def make_fetch(key):
        async def fetch():
            calls[key] += 1
            if gate is not None:
                await gate.wait()
            value = values[key]
            if isinstance(value, Exception):
                raise value
            return value
        return fetch
    return {key: make_fetch(key) for key in SOURCES}


def validate(response):
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    VALIDATOR.validate(response.json())
    return response.json()


@pytest.mark.parametrize("total_usage,average,days", [(0, 0, None), (28, 4, 30)])
def test_schema_swr_concurrency_and_independent_ledger(config, total_usage, average, days):
    async def run():
        clock, gate, calls = Clock(), asyncio.Event(), Counter()
        app = make_app(config, clock, fake_fetchers(snapshots(total_usage), calls, gate))
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        ) as client:
            try:
                assert not calls
                for _ in range(3):
                    health = await client.get("/api/health")
                    assert health.json() == {"status": "ok", "generated_at": utc_string(clock.now)}
                    assert health.headers["cache-control"] == "no-store"
                    clock.advance(1801)
                    await asyncio.sleep(0)
                assert not calls
                cold = validate(await asyncio.wait_for(client.get("/api/quota"), timeout=1))
                assert cold["cache"]["refreshing"]
                assert cold["providers"]["claude"]["status"] == "banned"
                for key in ("chatgpt", "gemini", "workbuddy"):
                    provider = cold["providers"][key]
                    assert provider["status"] == "error" and provider["refreshing"] and not provider["stale"]
                    assert provider["error_message"] is None and provider["fetched_at"] is None
                assert cold["providers"]["workbuddy"]["usage_7d"] is None
                assert cold["providers"]["workbuddy"]["usage_refreshing"]
                gate.set()
                await app.state.quota_cache.close()
                fresh = validate(await client.get("/api/quota?force=1"))
                assert not fresh["cache"]["refreshing"]
                assert all(fresh["providers"][key]["status"] == "ok" for key in ("chatgpt", "gemini", "workbuddy"))
                usage = fresh["providers"]["workbuddy"]["usage_7d"]
                assert usage["daily_avg_credits"] == average and usage["estimated_days_remaining"] == days
                assert calls == dict.fromkeys(SOURCES, 1)
                gate.clear()
                clock.advance(900)
                await asyncio.sleep(0)
                assert calls == dict.fromkeys(SOURCES, 1)
                requests = [client.get("/api/quota?force=1") for _ in range(30)]
                replies = await asyncio.wait_for(asyncio.gather(*requests), timeout=1)
                for reply in replies:
                    expired = validate(reply)
                    assert expired["cache"]["refreshing"]
                    assert expired["providers"]["chatgpt"]["status"] == "stale"
                    assert expired["providers"]["chatgpt"]["windows"][0]["remaining_pct"] == 42
                    assert expired["providers"]["workbuddy"]["refreshing"]
                    assert not expired["providers"]["workbuddy"]["usage_refreshing"]
                assert calls == dict(chatgpt=2, gemini=1, workbuddy=2, workbuddy_usage=1)
                gate.set()
                await app.state.quota_cache.close()
                for _ in range(5):
                    assert not validate(await client.get("/api/quota?force=1"))["cache"]["refreshing"]
                assert calls == dict(chatgpt=2, gemini=1, workbuddy=2, workbuddy_usage=1)
            finally:
                gate.set()
    asyncio.run(run())


@pytest.mark.parametrize("ttl", [300, 1200])
def test_backoff_retains_snapshot_and_disabled_is_terminal(config, ttl):
    config.providers.gemini.snapshot_source = "disabled"
    config.cache.ttls.chatgpt = ttl

    async def run():
        clock, calls, results = Clock(), Counter(), snapshots()
        results["workbuddy"] = SignInRequired("private upstream account message")
        app = make_app(config, clock, fake_fetchers(results, calls))
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        ) as client:
            await client.get("/api/quota")
            await app.state.quota_cache.close()
            success = validate(await client.get("/api/quota"))["providers"]
            assert success["gemini"]["error_message"] == DISABLED
            assert success["workbuddy"]["status"] == "error" and success["workbuddy"]["error_message"] == SIGN_IN
            assert calls["gemini"] == 0
            results["chatgpt"] = RuntimeError("upstream error")
            clock.advance(ttl)
            for attempts, backoff in enumerate((300, 900, 1800, 1800), 2):
                delay = max(ttl, backoff)
                assert validate(await client.get("/api/quota"))["providers"]["chatgpt"]["refreshing"]
                await app.state.quota_cache.close()
                provider = validate(await client.get("/api/quota"))["providers"]["chatgpt"]
                assert provider["status"] == "stale" and provider["stale"] and not provider["refreshing"]
                assert provider["error_message"] == UNAVAILABLE
                assert provider["windows"][0]["remaining_pct"] == success["chatgpt"]["windows"][0]["remaining_pct"]
                assert provider["fetched_at"] == success["chatgpt"]["fetched_at"]
                clock.advance(delay - 1)
                assert not validate(await client.get("/api/quota"))["providers"]["chatgpt"]["refreshing"]
                assert calls["chatgpt"] == attempts
                clock.advance(1)
            results["chatgpt"] = snapshots()["chatgpt"]
            await client.get("/api/quota")
            await app.state.quota_cache.close()
            assert validate(await client.get("/api/quota"))["providers"]["chatgpt"]["status"] == "ok"
    asyncio.run(run())


def test_redaction_disk_and_warm_restart(config, caplog):
    private = {
        "email": "sample-user@example.invalid", "uid": "uid-sample-private",
        "accountId": "acct-sample-private", "accessToken": "token-sample-private",
        "host": "192.168.99.7", "domain": "internal.example.invalid",
        "trace": "Traceback (most recent call last)",
    }
    limits = {"rateLimits": {"planType": private["uid"], "primary": {
        "windowDurationMins": 300, "usedPercent": 6, "resetsAt": 1796718780, **private,
    }}, **private}
    raw_gemini = {"status": "SUCCESS", "num_turns": 0, **private, "command": {"data": {
        "groups": [{"name": "Gemini Models", "buckets": [{"id": "gemini-weekly", "remaining_fraction": .5,
                                                         "reset_time": private["domain"], **private}]}],
    }}}

    async def run():
        clock, calls, data = Clock(), Counter(), snapshots()
        data["chatgpt"] = chatgpt.normalize(limits, {"account": {"planType": private["accountId"], **private}})
        data["gemini"] = gemini.normalize(raw_gemini)

        async def billing(authored_result, body):
            assert authored_result == "get-user-resource-summary" and body == {}
            return dict(TotalCredits="500", SubscriptionPackageName=private["email"],
                        CreditGroups=[dict(Kind="plan_base", CapacityUnit="credits", TotalCount=1,
                                           CycleTotalCapacity="500", CycleUsedCapacity="0", CycleRemainCapacity="500")],
                        **private)

        data["workbuddy"] = await workbuddy.balance(type("BillingStub", (), {"post": staticmethod(billing)})(),
                                                    config.providers.workbuddy, clock.now)
        app = make_app(config, clock, fake_fetchers(data, calls))
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        ) as client:
            validate(await client.get("/api/quota"))
            await app.state.quota_cache.close()
            success = await client.get("/api/quota")
            validate(success)
            persisted = config.cache.disk_path.read_text(encoding="utf-8")
            VALIDATOR.validate(json.loads(persisted))
            assert not list(config.cache.disk_path.parent.glob("tmp*"))
            for value in private.values():
                assert value not in success.text and value not in persisted

        restart = make_app(config, clock, fake_fetchers(data, calls))
        async with restart.router.lifespan_context(restart), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=restart), base_url="http://testserver",
        ) as client:
            warm = validate(await client.get("/api/quota"))
            assert warm == success.json()
            assert calls == dict.fromkeys(SOURCES, 1)
            clock.advance(1800)
            for key in SOURCES:
                data[key] = RuntimeError(str(private))
            await client.get("/api/quota")
            await restart.state.quota_cache.close()
            failure = await client.get("/api/quota")
            assert validate(failure)["providers"]["chatgpt"]["error_message"] == UNAVAILABLE
            persisted = config.cache.disk_path.read_text(encoding="utf-8")
            VALIDATOR.validate(json.loads(persisted))
            for value in private.values():
                assert value not in failure.text and value not in persisted and value not in caplog.text
    with caplog.at_level(logging.WARNING, logger="backend"):
        asyncio.run(run())


def test_static_spa_cors_and_unknown_api(config, tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<main>Dashboard</main>", encoding="utf-8")
    (dist / "asset.js").write_text("const asset = 1", encoding="utf-8")
    calls = Counter()
    app = make_app(config, Clock(), fake_fetchers(snapshots(), calls), dist)
    async def run():
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        ) as client:
            for path in ("/", "/dashboard/settings"):
                assert (await client.get(path)).text == "<main>Dashboard</main>"
            assert (await client.get("/asset.js")).text == "const asset = 1"
            for path in ("/api/missing", "/api", "/api/quota/"):
                response = await client.get(path)
                assert response.status_code == 404 and response.json() == {"detail": "Not Found"}
            allowed = config.cors_origins[0]
            health = await client.get("/api/health", headers={"Origin": allowed})
            assert health.headers["access-control-allow-origin"] == allowed
            health = await client.get("/api/health", headers={"Origin": "https://other.invalid"})
            assert "access-control-allow-origin" not in health.headers
            assert not calls
    asyncio.run(run())


def test_config_errors_and_timezone(monkeypatch, tmp_path):
    path = tmp_path / "settings.json"
    monkeypatch.setenv("AI_QUOTA_CONFIG", str(path))
    with pytest.raises(ConfigError, match="Config file missing"):
        load_settings()
    settings = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    settings["providers"]["workbuddy"]["cycle_timezone"] = "Invalid/Zone"
    path.write_text(json.dumps(settings), encoding="utf-8")
    with pytest.raises(ConfigError, match="IANA time zone"):
        load_settings()
    settings["providers"]["workbuddy"]["cycle_timezone"] = "Asia/Shanghai"
    path.write_text(json.dumps(settings), encoding="utf-8")
    assert load_settings().providers.workbuddy.cycle_timezone == "Asia/Shanghai"


def test_usage_endpoint_daily_rate_limit_and_persistence(config):
    usage_calls = Counter()
    quota_calls = Counter()

    async def fetch_cg():
        usage_calls["chatgpt"] += 1
        return DailyUsageSnapshot(
            unit="tokens",
            daily={"2026-12-08": 5000000.0, "2026-12-07": 2000000.0},
            summary=UsageSummary(lifetime_total=7000000.0, peak_daily=5000000.0, current_streak_days=2),
        )

    async def fetch_wb(existing, fetched_at):
        usage_calls["workbuddy"] += 1
        return DailyUsageSnapshot(
            unit="credits",
            daily={"2026-12-08": 42.5},
            coverage_start="2026-09-10",
        )

    usage_fetchers = {"chatgpt": fetch_cg, "workbuddy": fetch_wb}

    async def run():
        clock = Clock()
        app = make_app(config, clock, fake_fetchers(snapshots(), quota_calls), usage_fetchers=usage_fetchers)
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver",
        ) as client:
            # Quota requests never trigger daily usage fetches
            await client.get("/api/quota")
            await app.state.quota_cache.close()
            assert not usage_calls

            cold = (await client.get("/api/usage")).json()
            assert cold["cache"]["refreshing"]
            assert cold["providers"]["gemini"]["status"] == "unsupported"
            assert cold["providers"]["claude"]["status"] == "banned"
            await app.state.usage_cache.close()

            fresh = (await client.get("/api/usage")).json()
            assert not fresh["cache"]["refreshing"]
            assert fresh["providers"]["chatgpt"]["status"] == "ok"
            assert fresh["providers"]["chatgpt"]["daily"] == [
                {"date": "2026-12-07", "value": 2000000},
                {"date": "2026-12-08", "value": 5000000},
            ]
            assert fresh["providers"]["workbuddy"]["daily"] == [{"date": "2026-12-08", "value": 42.5}]
            assert usage_calls == {"chatgpt": 1, "workbuddy": 1}

            # Within 24h (86400s), repeated calls never refetch
            clock.advance(86399)
            again = (await client.get("/api/usage")).json()
            assert not again["cache"]["refreshing"]
            assert usage_calls == {"chatgpt": 1, "workbuddy": 1}

        # Warm restart before 24h preserves disk cache and does not refetch
        restart = make_app(config, clock, fake_fetchers(snapshots(), quota_calls), usage_fetchers=usage_fetchers)
        async with restart.router.lifespan_context(restart), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=restart), base_url="http://testserver",
        ) as client:
            warm = (await client.get("/api/usage")).json()
            assert not warm["cache"]["refreshing"]
            assert warm["providers"]["chatgpt"]["status"] == "ok"
            assert usage_calls == {"chatgpt": 1, "workbuddy": 1}

            # After 24h elapses, triggers refresh once
            clock.advance(1)
            expired = (await client.get("/api/usage")).json()
            assert expired["cache"]["refreshing"]
            await restart.state.usage_cache.close()
            assert usage_calls == {"chatgpt": 2, "workbuddy": 2}

            # Hot-reloading Gemini manual usage JSON immediately switches Gemini to ok
            manual_path = config.providers.gemini.usage_manual_path
            manual_path.parent.mkdir(parents=True, exist_ok=True)
            manual_path.write_text(json.dumps({
                "schema_version": 1,
                "unit": "tokens",
                "timezone": "Asia/Shanghai",
                "synced_at": "2026-12-08T05:00:00Z",
                "daily": {"2026-12-08": 12345678, "2026-12-07": 4500000},
                "private_ignored": "should-never-appear",
            }), encoding="utf-8")
            with_gem = (await client.get("/api/usage")).json()
            assert "should-never-appear" not in json.dumps(with_gem)
            gem = with_gem["providers"]["gemini"]
            assert gem["status"] == "ok" and gem["source"] == "local_sync"
            assert gem["fetched_at"] == "2026-12-08T05:00:00Z"
            assert gem["daily"] == [
                {"date": "2026-12-07", "value": 4500000},
                {"date": "2026-12-08", "value": 12345678},
            ]

            # Claude archive keeps banned status while supplying historical daily tokens for combined view
            claude_path = config.providers.claude.usage_archive_path
            claude_path.write_text(json.dumps({
                "schema_version": 1,
                "unit": "tokens",
                "timezone": "Asia/Shanghai",
                "synced_at": "2026-12-08T05:00:00Z",
                "daily": {"2026-11-12": 24000000},
            }), encoding="utf-8")
            with_claude = (await client.get("/api/usage")).json()
            cl = with_claude["providers"]["claude"]
            assert cl["status"] == "banned" and cl["fetched_at"] is None
            assert cl["daily"] == [{"date": "2026-11-12", "value": 24000000}]

    asyncio.run(run())
