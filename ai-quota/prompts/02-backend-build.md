# Role & Objective
You are the Backend Engineer for `ai-quota` (working directory: `[REDACTED]`).
Implement the complete, production-ready Python backend service, unit/contract test suite, and `[REDACTED]` deployment files strictly conforming to the **frozen contract** in `plan/api-contract.md` and `config.example.json`.

# Success Criteria & Done Definition
- Backend serves `GET /api/quota`, `GET /api/health`, and static `frontend/dist/` assets, conforming 100% to `plan/api-contract.md`.
- All automated checks pass via `uv run pytest`:
  1. JSON schema contract validation for every provider state (`ok`, `stale`, `error`, `banned`, cold-start loading).
  2. Pacing / Usage-Speed math tests: normal `<100%`, exact `100%`, ample `>100%` (`bar_pct` clamped at `100`), `remaining_pct = 0`, `remaining_pct = 100`, `reset_at <= now` (`state = "resetting"`, `bar_pct = 100`), missing/invalid fields (`state = "unavailable"`), and WorkBuddy `daily_avg_credits = 0` & `> 0` + monthly 500 base pacing.
  3. On-demand SWR caching & hard rate-limit tests:
     - Zero background cron/polling when idle (refreshes trigger ONLY on `GET /api/quota` when expired).
     - Request on expired cache returns existing cached snapshot immediately with `refreshing: true` and kicks off background refresh without blocking HTTP response.
     - Single-flight + hard cooldown: N concurrent requests on expired cache trigger at most 1 upstream fetch per provider; repeated requests within TTL NEVER trigger another upstream fetch.
     - Failure backoff: upstream error preserves last good snapshot (`status: "stale"`, `stale: true`, safe `error_message`) and backs off (`max(ttl, 300s) -> 900s -> 1800s`).
     - Warm restart: sanitized cache persists atomically to `data/cache.json` and loads cleanly on startup.
  4. Security & PII redaction tests: assert zero leakage of emails, UIDs, account IDs, tokens, raw tracebacks, LAN IPs, or private domains in both `/api/quota` responses (success & error paths) and `data/cache.json`.
- Deployment artifacts (`deploy/ai-quota.service` systemd unit + concise `deploy/README.md`) are ready for `[REDACTED]` (`[REDACTED]:18765`).

<instructions>
1. **Stack & Ownership Boundaries**:
   - Python 3.11+ managed with `uv` (`pyproject.toml`, FastAPI + Uvicorn + Pydantic v2 + httpx or urllib; minimal dependencies).
   - Own ONLY `backend/`, `tests/`, `deploy/`, `pyproject.toml`, and `.gitignore`. Do NOT edit `frontend/` (owned by Gemini/Antigravity) or alter `plan/api-contract.md`.
   - Load config from `AI_QUOTA_CONFIG` env var (default `./config.json`, falling back cleanly with a clear error if missing; validate `cycle_timezone` as a valid IANA zone via `zoneinfo.ZoneInfo`).
2. **Verified Provider Adapters (`backend/providers/`)** — use exact Phase 0 findings from `plan/probe-report.md`:
   - `chatgpt.py`:
     - Run `codex app-server --listen stdio://` over async subprocess (`initialize` → `initialized` → `account/read {"refreshToken": false}` → `account/rateLimits/read`), with bounded timeout (e.g. 15s) and clean subprocess termination (no zombies).
     - Prefer `rateLimitsByLimitId["codex"]`, fallback to `rateLimits`. Classify windows by `windowDurationMins` (`300 -> 5h`, `10080 -> weekly`), ordered `5h` then `weekly`.
     - Map `planType` (`plus -> Plus`, `pro -> Pro`, `team -> Team`, `enterprise -> Enterprise`), else `config.providers.chatgpt.plan_name`. Renewal date from config (`renewal_source: "config"` or `"unknown"`).
   - `gemini.py`:
     - Support `snapshot_source`: `"swr_cli"` (default), `"manual_local"`, `"disabled"`.
     - In `"swr_cli"` mode: run `agy usage --json` headlessly (`num_turns: 0`, bounded timeout e.g. 20s, clean termination). Filter strictly to the first-party Gemini pool (`name == "Gemini Models"` or buckets `gemini-5h` / `gemini-weekly`); **discard** the `Claude and GPT models` (`3p-*`) pool completely.
     - Normalize `remaining_fraction * 100`, `window_seconds` (`18000` for `5h`, `604800` for `weekly`), and treat `1970-01-01T00:00:00Z` / invalid dates as `null`.
     - In `"manual_local"` mode: read normalized or raw `agy usage --json` output from `manual_snapshot_path` without spawning `agy`.
   - `workbuddy.py`:
     - Read CodeBuddy CLI auth export (`~/.local/share/CodeBuddyExtension/Data/Public/auth/Tencent-Cloud.coding-copilot.info`, or `XDG_DATA_HOME`) using the strict validation pattern from `[REDACTED]`.
     - Fetch `get-user-resource-summary` (`plan_base` & `benefit` groups using `Decimal` arithmetic).
     - Best-effort fetch `get-user-resource-free-packages` & `get-user-resource-paid-packages` (paginated, verifying completeness against `TotalCount`) to populate:
       - `base_monthly`: `cycle_start_at`, exclusive `reset_at = CycleEndTime + 1s` (UTC+08:00 -> UTC), `reset_source: "api"`; if listing fails/incomplete and `base_reset_fallback == "calendar_month"`, compute calendar month in `cycle_timezone` (`reset_source: "config"`).
       - `bonus_credits`: `active_grant_count` (count of benefit rows with remaining > 0), `nearest_expiry` (earliest exclusive cutoff among positive-balance benefit grants), and `nearest_expiry_credits` (sum of remaining credits at that earliest cutoff); if listing fails/incomplete, set all three to `null`.
     - Independently cached 7-day ledger (`workbuddy_usage` TTL = `1800s`): query exact 7×24h `[now - 7d, now)` via `get-user-request-usage` with full pagination + dedup; compute `total_credits`, `daily_avg_credits = total_credits / 7`, `estimated_days_remaining = total_remaining_credits / daily_avg_credits` (or `null` when `daily_avg_credits <= 0`).
   - `claude.py`:
     - Pure config adapter returning `status: "banned"` with configured `error_title` & `error_description`.
3. **On-Demand SWR Cache Manager (`backend/cache.py`)**:
   - No background polling loops when idle; refreshes trigger ONLY inside `GET /api/quota` when a source is expired and past backoff.
   - Independent per-source `asyncio.Lock` (single-flight), hard minimum interval `>= ttl`, exponential failure backoff (`max(ttl, 300s) -> 900s -> 1800s`).
   - Atomic sanitized persistence to `config.cache.disk_path` (`data/cache.json`).
   - Strictly map all exceptions to allowlisted safe user strings (`"Quota temporarily unavailable."`, `"Sign-in required."`, `"Source disabled."`); log sanitized diagnostics server-side only (never log tokens/headers).
4. **Static Assets & HTTP Hardening**:
   - Serve `frontend/dist` at `/` when directory exists (SPA fallback for non-`/api/*`; JSON `404` for unknown `/api/*`).
   - Set `Cache-Control: no-store` on `/api/quota` and `/api/health`.
   - Enable CORS strictly for `config.cors_origins`.
   - No public force-refresh parameter.
5. **Open-Source Hygiene**:
   - `.gitignore` must exclude `config.json`, `data/`, `.env`, `.venv/`, `__pycache__/`, `*.pyc`, `*.log`, `node_modules/`, `frontend/dist/`.
   - Zero personal domains, emails, UIDs, tokens, SSH paths, or hardcoded LAN IPs in tracked files.
</instructions>

<uncertainty_and_ambiguity>
- If any detail in `plan/api-contract.md` conflicts with observed CLI behavior on `[REDACTED]`, stop and report the exact conflict instead of silently changing the contract.
- For minor internal implementation choices (module layout, logging format), pick the simplest clean default and list assumptions in your summary.
</uncertainty_and_ambiguity>

<output_contract>
- Create backend implementation under `backend/`, tests under `tests/`, deployment files under `deploy/`, `pyproject.toml`, and `.gitignore`.
- Write a concise summary in `handoff/backend-summary.md` (and report in chat, conclusion first): changed files, exact `uv run pytest` command & result, optional live smoke test result against `[REDACTED]`, and any open risks.
</output_contract>

<tool_and_persistence_rules>
- Allowed: creating/editing files under `backend/`, `tests/`, `deploy/`, `pyproject.toml`, `.gitignore`, `handoff/backend-summary.md`; running `uv run pytest`; optional read-only smoke test on `[REDACTED]`.
- Forbidden: editing `frontend/` or `plan/api-contract.md`, running `git commit` or `git push`, modifying existing Docker containers on `bot` or existing auth files on `[REDACTED]`.
- Stop-loss: halt after 2 failed fix attempts on the same error and report diagnostics.
</tool_and_persistence_rules>

<context>
<doc id="1" title="Authoritative Project Docs">
Read before coding:
- `[REDACTED]` (FROZEN contract — follow field-for-field)
- `[REDACTED]` (verified CLI/API behavior & exact response shapes on `[REDACTED]`)
- `[REDACTED]`
- `[REDACTED]` (reference auth & ledger paginator)
</doc>
</context>
