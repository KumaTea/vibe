import asyncio
import json
from datetime import UTC, datetime

from backend.models import CHATGPT_PLANS, WINDOWS, Window, WindowedSnapshot, clamp_percent, numeric, utc_string
from backend.providers.common import SignInRequired, cli


class CodexRPC:
    def __init__(self, process):
        self.process = process
        self.request_id = 0

    async def send(self, message: dict) -> None:
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        await self.process.stdin.drain()

    async def request(self, method: str, params: dict | None = None) -> dict:
        self.request_id += 1
        message = {"id": self.request_id, "method": method}
        if params is not None:
            message["params"] = params
        await self.send(message)
        while line := await self.process.stdout.readline():
            response = json.loads(line)
            if not isinstance(response, dict) or "method" in response or response.get("id") != self.request_id:
                continue
            if "error" in response:
                error = response["error"]
                if isinstance(error, dict) and error.get("code") in (401, 403):
                    raise SignInRequired
                break
            result = response.get("result")
            if isinstance(result, dict):
                return result
            break
        raise ValueError("Invalid Codex response")


def normalize(limits: dict, account: dict) -> WindowedSnapshot:
    by_id = limits.get("rateLimitsByLimitId")
    preferred = by_id.get("codex") if isinstance(by_id, dict) else None
    quota = preferred if preferred is not None else limits["rateLimits"]
    windows = []
    for key in ("primary", "secondary"):
        item = quota.get(key)
        if not isinstance(item, dict):
            continue
        duration = item.get("windowDurationMins")
        window_id = next((name for name, (_, seconds) in WINDOWS.items() if seconds / 60 == duration), None)
        if window_id is None:
            continue
        used = numeric(item.get("usedPercent"))
        used = clamp_percent(used) if used is not None else None
        unix_seconds = numeric(item.get("resetsAt"))
        reset = None
        if unix_seconds is not None:
            try:
                reset = utc_string(datetime.fromtimestamp(unix_seconds, UTC))
            except (OSError, OverflowError, ValueError):
                pass
        windows.append(Window(id=window_id, remaining_pct=None if used is None else 100 - used,
                              used_pct=used, reset_at=reset))
    identity = account.get("account") or {}
    plan = next(
        (CHATGPT_PLANS[value] for value in (quota.get("planType"), identity.get("planType"))
         if isinstance(value, str) and value in CHATGPT_PLANS), None
    )
    return WindowedSnapshot(windows=windows, plan_name=plan)


async def fetch() -> WindowedSnapshot:
    async with asyncio.timeout(15), cli("codex", "app-server", "--listen", "stdio://") as process:
        rpc = CodexRPC(process)
        await rpc.request("initialize", {"clientInfo": {"name": "ai-quota", "version": "0.1.0"}})
        await rpc.send({"method": "initialized"})
        account = await rpc.request("account/read", {"refreshToken": False})
        if account.get("requiresOpenaiAuth") is True and account.get("account") is None:
            raise SignInRequired
        return normalize(await rpc.request("account/rateLimits/read"), account)
