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
from backend.models import BalanceSnapshot, BonusCredits, LedgerSnapshot, MonthlyBase, Window, WindowedSnapshot, utc_string
from backend.providers import chatgpt, gemini, workbuddy
from backend.providers.common import DISABLED, SIGN_IN, UNAVAILABLE, SignInRequired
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


def make_app(config, clock, fetchers, dist=None):
    return create_app(config, now=lambda: clock.now, elapsed=lambda: clock.elapsed, fetchers=fetchers,
                      **({"dist": dist} if dist is not None else {}))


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
                clock.advance(600)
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
                assert calls == dict(chatgpt=2, gemini=2, workbuddy=2, workbuddy_usage=1)
                gate.set()
                await app.state.quota_cache.close()
                for _ in range(5):
                    assert not validate(await client.get("/api/quota?force=1"))["cache"]["refreshing"]
                assert calls == dict(chatgpt=2, gemini=2, workbuddy=2, workbuddy_usage=1)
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
            clock.advance(600)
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
