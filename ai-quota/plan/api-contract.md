# Frozen API Contract — `ai-quota` (v1)

> **Status**: FROZEN (Phase 1 complete). Authoritative single source of truth for both `backend/` (GPT) and `frontend/` (Gemini).

---

## 1. Endpoints

| Method & Path | Purpose | Headers |
|---|---|---|
| `GET /api/quota` | Returns the full 4-provider quota snapshot (always `200 OK`, even on cold start or partial upstream failure). | `Content-Type: application/json`, `Cache-Control: no-store` |
| `GET /api/health` | Lightweight liveness check: `{"status": "ok", "generated_at": "<RFC3339 UTC>"}`. | `Content-Type: application/json`, `Cache-Control: no-store` |
| `GET /` & static assets | Serves built SPA from `frontend/dist/` when present (fallback `index.html` for non-`/api/*`; `404` JSON for unknown `/api/*`). | Standard static headers |

---

## 2. `GET /api/quota` Response Schema

All timestamps are **RFC 3339 UTC ending in `Z`**. Subscription renewal dates are `YYYY-MM-DD` calendar dates. Percentages are numeric values in `[0, 100]` (unrounded floats; UI formats decimals).

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "GET /api/quota response (v1)",
  "type": "object",
  "additionalProperties": false,
  "required": ["generated_at", "cache", "providers"],
  "properties": {
    "generated_at": {"$ref": "#/$defs/utc"},
    "cache": {
      "type": "object",
      "additionalProperties": false,
      "required": ["refreshing", "next_refresh_at", "ttls"],
      "properties": {
        "refreshing": {"type": "boolean"},
        "next_refresh_at": {"anyOf": [{"$ref": "#/$defs/utc"}, {"type": "null"}]},
        "ttls": {
          "type": "object",
          "additionalProperties": false,
          "required": ["chatgpt", "gemini", "workbuddy", "workbuddy_usage"],
          "properties": {
            "chatgpt": {"type": "integer", "minimum": 60},
            "gemini": {"type": "integer", "minimum": 60},
            "workbuddy": {"type": "integer", "minimum": 60},
            "workbuddy_usage": {"type": "integer", "minimum": 300}
          }
        }
      }
    },
    "providers": {
      "type": "object",
      "additionalProperties": false,
      "required": ["chatgpt", "gemini", "claude", "workbuddy"],
      "properties": {
        "chatgpt": {"$ref": "#/$defs/windowed_provider"},
        "gemini": {"$ref": "#/$defs/windowed_provider"},
        "claude": {"$ref": "#/$defs/claude"},
        "workbuddy": {"$ref": "#/$defs/workbuddy"}
      }
    }
  },
  "$defs": {
    "utc": {"type": "string", "format": "date-time", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T.*Z$"},
    "label": {"type": "string", "minLength": 1, "maxLength": 160},
    "percent": {"type": "number", "minimum": 0, "maximum": 100},
    "subscription": {
      "type": "object",
      "additionalProperties": false,
      "required": ["plan_name", "renewal_date", "renewal_source"],
      "properties": {
        "plan_name": {"anyOf": [{"$ref": "#/$defs/label"}, {"type": "null"}]},
        "renewal_date": {
          "anyOf": [
            {"type": "string", "format": "date", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"},
            {"type": "null"}
          ]
        },
        "renewal_source": {"enum": ["api", "config", "unknown"]}
      }
    },
    "pacing": {
      "type": "object",
      "additionalProperties": false,
      "required": ["state", "remaining_time_pct", "ratio", "bar_pct"],
      "properties": {
        "state": {"enum": ["ready", "resetting", "unavailable"]},
        "remaining_time_pct": {"anyOf": [{"$ref": "#/$defs/percent"}, {"type": "null"}]},
        "ratio": {"anyOf": [{"type": "number", "minimum": 0}, {"type": "null"}]},
        "bar_pct": {"anyOf": [{"$ref": "#/$defs/percent"}, {"type": "null"}]}
      }
    },
    "window": {
      "type": "object",
      "additionalProperties": false,
      "required": ["id", "label", "remaining_pct", "used_pct", "reset_at", "window_seconds", "pacing"],
      "properties": {
        "id": {"enum": ["5h", "weekly"]},
        "label": {"$ref": "#/$defs/label"},
        "remaining_pct": {"anyOf": [{"$ref": "#/$defs/percent"}, {"type": "null"}]},
        "used_pct": {"anyOf": [{"$ref": "#/$defs/percent"}, {"type": "null"}]},
        "reset_at": {"anyOf": [{"$ref": "#/$defs/utc"}, {"type": "null"}]},
        "window_seconds": {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "null"}]},
        "pacing": {"$ref": "#/$defs/pacing"}
      }
    },
    "windowed_provider": {
      "type": "object",
      "additionalProperties": false,
      "required": [
        "id",
        "name",
        "status",
        "fetched_at",
        "expires_at",
        "refreshing",
        "stale",
        "error_message",
        "subscription",
        "windows"
      ],
      "properties": {
        "id": {"enum": ["chatgpt", "gemini"]},
        "name": {"$ref": "#/$defs/label"},
        "status": {"enum": ["ok", "stale", "error"]},
        "fetched_at": {"anyOf": [{"$ref": "#/$defs/utc"}, {"type": "null"}]},
        "expires_at": {"anyOf": [{"$ref": "#/$defs/utc"}, {"type": "null"}]},
        "refreshing": {"type": "boolean"},
        "stale": {"type": "boolean"},
        "error_message": {"anyOf": [{"$ref": "#/$defs/label"}, {"type": "null"}]},
        "subscription": {"$ref": "#/$defs/subscription"},
        "windows": {"type": "array", "items": {"$ref": "#/$defs/window"}}
      }
    },
    "claude": {
      "type": "object",
      "additionalProperties": false,
      "required": [
        "id",
        "name",
        "status",
        "fetched_at",
        "expires_at",
        "refreshing",
        "stale",
        "error_message",
        "error_title",
        "error_description"
      ],
      "properties": {
        "id": {"const": "claude"},
        "name": {"$ref": "#/$defs/label"},
        "status": {"const": "banned"},
        "fetched_at": {"type": "null"},
        "expires_at": {"type": "null"},
        "refreshing": {"const": false},
        "stale": {"const": false},
        "error_message": {"anyOf": [{"$ref": "#/$defs/label"}, {"type": "null"}]},
        "error_title": {"$ref": "#/$defs/label"},
        "error_description": {"type": "string", "minLength": 1, "maxLength": 280}
      }
    },
    "base_monthly": {
      "type": "object",
      "additionalProperties": false,
      "required": [
        "quota",
        "remaining",
        "used",
        "cycle_start_at",
        "reset_source",
        "remaining_pct",
        "used_pct",
        "reset_at",
        "window_seconds",
        "pacing"
      ],
      "properties": {
        "quota": {"type": "number", "minimum": 0},
        "remaining": {"type": "number", "minimum": 0},
        "used": {"type": "number", "minimum": 0},
        "cycle_start_at": {"anyOf": [{"$ref": "#/$defs/utc"}, {"type": "null"}]},
        "reset_source": {"enum": ["api", "config", "unknown"]},
        "remaining_pct": {"anyOf": [{"$ref": "#/$defs/percent"}, {"type": "null"}]},
        "used_pct": {"anyOf": [{"$ref": "#/$defs/percent"}, {"type": "null"}]},
        "reset_at": {"anyOf": [{"$ref": "#/$defs/utc"}, {"type": "null"}]},
        "window_seconds": {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "null"}]},
        "pacing": {"$ref": "#/$defs/pacing"}
      }
    },
    "bonus_credits": {
      "type": "object",
      "additionalProperties": false,
      "required": [
        "remaining",
        "used",
        "grant_count",
        "active_grant_count",
        "varying_expiry",
        "nearest_expiry",
        "nearest_expiry_credits"
      ],
      "properties": {
        "remaining": {"type": "number", "minimum": 0},
        "used": {"type": "number", "minimum": 0},
        "grant_count": {"type": "integer", "minimum": 0},
        "active_grant_count": {"anyOf": [{"type": "integer", "minimum": 0}, {"type": "null"}]},
        "varying_expiry": {"const": true},
        "nearest_expiry": {"anyOf": [{"$ref": "#/$defs/utc"}, {"type": "null"}]},
        "nearest_expiry_credits": {"anyOf": [{"type": "number", "minimum": 0}, {"type": "null"}]}
      }
    },
    "usage_7d": {
      "type": "object",
      "additionalProperties": false,
      "required": [
        "total_credits",
        "daily_avg_credits",
        "estimated_days_remaining",
        "fetched_at",
        "expires_at",
        "window_start_at",
        "window_end_at",
        "stale"
      ],
      "properties": {
        "total_credits": {"type": "number", "minimum": 0},
        "daily_avg_credits": {"type": "number", "minimum": 0},
        "estimated_days_remaining": {"anyOf": [{"type": "number", "minimum": 0}, {"type": "null"}]},
        "fetched_at": {"$ref": "#/$defs/utc"},
        "expires_at": {"$ref": "#/$defs/utc"},
        "window_start_at": {"$ref": "#/$defs/utc"},
        "window_end_at": {"$ref": "#/$defs/utc"},
        "stale": {"type": "boolean"}
      }
    },
    "workbuddy": {
      "type": "object",
      "additionalProperties": false,
      "required": [
        "id",
        "name",
        "status",
        "fetched_at",
        "expires_at",
        "refreshing",
        "stale",
        "error_message",
        "total_remaining_credits",
        "plan_name",
        "base_monthly",
        "bonus_credits",
        "usage_7d",
        "usage_refreshing"
      ],
      "properties": {
        "id": {"const": "workbuddy"},
        "name": {"$ref": "#/$defs/label"},
        "status": {"enum": ["ok", "stale", "error"]},
        "fetched_at": {"anyOf": [{"$ref": "#/$defs/utc"}, {"type": "null"}]},
        "expires_at": {"anyOf": [{"$ref": "#/$defs/utc"}, {"type": "null"}]},
        "refreshing": {"type": "boolean"},
        "stale": {"type": "boolean"},
        "error_message": {"anyOf": [{"$ref": "#/$defs/label"}, {"type": "null"}]},
        "total_remaining_credits": {"anyOf": [{"type": "number", "minimum": 0}, {"type": "null"}]},
        "plan_name": {"anyOf": [{"$ref": "#/$defs/label"}, {"type": "null"}]},
        "base_monthly": {"anyOf": [{"$ref": "#/$defs/base_monthly"}, {"type": "null"}]},
        "bonus_credits": {"anyOf": [{"$ref": "#/$defs/bonus_credits"}, {"type": "null"}]},
        "usage_7d": {"anyOf": [{"$ref": "#/$defs/usage_7d"}, {"type": "null"}]},
        "usage_refreshing": {"type": "boolean"}
      }
    }
  }
}
```

---

## 3. On-Demand SWR Caching & Rate Limiting Semantics

- **Zero Idle Polling**: No background cron or periodic timer runs when nobody visits. Upstream queries are triggered **exclusively on-demand** by incoming `GET /api/quota` requests whose cache entry is expired.
- **Immediate Cached Response**: `GET /api/quota` ALWAYS returns immediately without waiting for upstream CLIs/APIs:
  - If a valid or stale cached snapshot exists (in memory or loaded from disk `data/cache.json` on startup), return it right away.
  - If a provider's cache is expired (or cold-miss) and past its cooldown/backoff, schedule an async background task for that provider (guarded by a per-provider `asyncio.Lock` single-flight guard) and return `refreshing: true`.
  - Frontend seeing `cache.refreshing === true` performs up to 3 lightweight follow-up polls (`2.5s`, `4s`, `6s`) to smoothly update cards once the background refresh completes.
- **Per-Provider Default TTLs & Hard Cooldown** (configurable in `config.json`):
  - `chatgpt`: `300s` (5 min)
  - `gemini`: `600s` (10 min — conservative cooldown for `agy usage --json`; also supports `snapshot_source: "manual_local"` or `"disabled"`)
  - `workbuddy` (balance + package listing): `300s` (5 min)
  - `workbuddy_usage` (7-day ledger): `1800s` (30 min)
  - Regardless of public traffic volume, each source enforces a hard minimum interval `>= ttl` between upstream calls. Public endpoints MUST NOT accept any `force=1` bypass.
- **Failure Handling & Backoff**:
  - Retain the last good snapshot with `status: "stale"`, `stale: true`, and a safe allowlisted `error_message` (e.g., `"Quota temporarily unavailable."` or `"Sign-in required."`).
  - Back off failed attempts per source: `max(ttl, 300s) → 900s → 1800s` (capped at `1800s`).
  - On cold start with no disk cache yet: return `status: "error"`, `stale: false`, `refreshing: true`, `error_message: null`, empty `windows: []` / null blocks until the first attempt completes.
- **Disk Persistence**:
  - Persist ONLY the strictly sanitized, normalized snapshots to `data/cache.json` (gitignored, atomic temp-file rename). Never persist raw upstream responses, tokens, or PII.

---

## 4. Provider Mapping Rules

### ChatGPT (`chatgpt`)
- Adapter invokes `codex app-server --listen stdio://` (`initialize` → `initialized` → `account/read {"refreshToken": false}` → `account/rateLimits/read`), using normal host Codex login (`~/.codex/auth.json`).
- Prefer `rateLimitsByLimitId["codex"]` if present, else `rateLimits`.
- Map windows by `windowDurationMins`: `300 → id: "5h", label: "5 小时额度", window_seconds: 18000`; `10080 → id: "weekly", label: "周额度", window_seconds: 604800`. Always order `5h` before `weekly`.
- `remaining_pct = clamp(100 - usedPercent, 0, 100)`, `used_pct = clamp(usedPercent, 0, 100)`, `reset_at = unix_seconds_to_utc(resetsAt)`.
- `subscription.plan_name`: map API `planType` (e.g., `"plus" → "Plus"`, `"pro" → "Pro"`, `"team" → "Team"`) if recognized, else `config.providers.chatgpt.plan_name`.
- `subscription.renewal_date`: `config.providers.chatgpt.renewal_date` (`renewal_source: "config"` if set, else `"unknown"`).

### Gemini (`gemini`)
- Default `snapshot_source: "swr_cli"`: invokes `agy usage --json` headlessly (`num_turns: 0`) under per-provider SWR + conservative TTL (`600s` default). Also supports `"manual_local"` (reads an operator-updated local snapshot file without spawning `agy`) and `"disabled"`.
- Filter strictly to the **first-party Gemini pool** (`name == "Gemini Models"` or bucket IDs `gemini-5h` / `gemini-weekly`). **Explicitly discard** the `Claude and GPT models` (`3p-*`) pool.
- Map `gemini-5h → id: "5h", label: "5 小时额度", window_seconds: 18000` and `gemini-weekly → id: "weekly", label: "周额度", window_seconds: 604800`, ordered `5h` then `weekly`.
- `remaining_pct = clamp(remaining_fraction * 100, 0, 100)`, `used_pct = clamp(100 - remaining_pct, 0, 100)`.
- Treat epoch sentinel (`1970-01-01T00:00:00Z`) or invalid dates as `reset_at: null`.
- `subscription.plan_name` & `renewal_date`: from `config.providers.gemini`.

### Claude (`claude`)
- Always returns `status: "banned"`, `error_title` and `error_description` from `config.providers.claude`, `error_message = error_title`, `fetched_at: null`, `expires_at: null`, `refreshing: false`, `stale: false`.

### WorkBuddy (`workbuddy`)
- Uses CodeBuddy CLI local login (`~/.local/share/CodeBuddyExtension/Data/Public/auth/Tencent-Cloud.coding-copilot.info`) to call:
  1. `POST /billing/meter/get-user-resource-summary` (`{}`) → `total_remaining_credits`, `plan_name`, `plan_base` (`quota`, `remaining`, `used`), `benefit` (`remaining`, `used`, `grant_count`).
  2. `POST /billing/meter/get-user-resource-free-packages` & `get-user-resource-paid-packages` (best-effort; paginated with completeness check):
     - Matches `plan_base` package row → `cycle_start_at` and exclusive `reset_at = CycleEndTime + 1s` (UTC+08:00 → UTC), `reset_source: "api"`, `window_seconds = reset_at - cycle_start_at`.
     - If package listing fails/incomplete AND `base_reset_fallback == "calendar_month"`: compute `[start_of_month, start_of_next_month)` in `cycle_timezone` with `reset_source: "config"`.
     - Scans all positive-balance `benefit` rows → `active_grant_count`, `nearest_expiry` (earliest exclusive cutoff `CycleEndTime + 1s`), and `nearest_expiry_credits` (sum of remaining credits expiring at that earliest cutoff). If listing fails/incomplete, set `active_grant_count: null`, `nearest_expiry: null`, `nearest_expiry_credits: null`.
  3. `POST /billing/meter/get-user-request-usage` (cached separately at `workbuddy_usage` TTL = `1800s`):
     - Queries 7 exact 24-hour periods `[now - 7d, now)` converted to inclusive UTC+08:00 bounds with full pagination & deduplication (per `wb_credit.py`).
     - `daily_avg_credits = total_credits / 7`.
     - `estimated_days_remaining = total_remaining_credits / daily_avg_credits` if `daily_avg_credits > 0` and balance known, else `null`.

---

## 5. Usage-Speed (Pacing) Formula (Shared by Backend & Frontend)

Evaluated at `now` (`generated_at` on server; live clock on client):

| Condition | `state` | `remaining_time_pct` | `ratio` | `bar_pct` |
|---|---|---|---|---|
| Missing/invalid `reset_at`, `window_seconds <= 0`, or `remaining_pct == null` | `"unavailable"` | `null` | `null` | `null` |
| `reset_at <= now` | `"resetting"` | `0` | `null` | `100` |
| `reset_at > now` | `"ready"` | `100 * clamp((reset_at - now) / window_seconds, 0, 1)` | `remaining_pct / remaining_time_pct` | `min(100, 100 * ratio)` |

- When `ratio >= 1.0` (e.g. `1.34` = `134%`), the bar fills cleanly to `100%` (never overflows), indicating current remaining quota will **not** run out at average pace before reset.
- For `base_monthly` (WorkBuddy 500 base credits), `remaining_pct = clamp(100 * remaining / quota, 0, 100)` when `quota > 0` (else `null`) and uses the exact same pacing table.

---

## 6. Security & PII Allowlist

- Strict output allowlist: ONLY fields defined in Section 2 may ever leave `/api/quota` or be written to `data/cache.json`.
- Forbidden anywhere in responses, logs-shown-to-clients, disk cache, or tracked code: emails, account IDs, UIDs, Bearer/OAuth/refresh tokens, raw exception tracebacks, private domains, SSH key paths, LAN IPs.
