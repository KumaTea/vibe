# Phase 0 quota probe report

**2026-12-08 · 11:34–11:41 SGT (03:34–03:41 UTC)**

Live quota or billing reads succeeded for all three providers on `[REDACTED]`. The `cfd` network namespace on `bot` reached an HTTP listener on `[REDACTED]` at the proposed deployment port. Both CLIs used the existing host login during the probe. The auth files' contents and modification times matched before and after the isolated runs.

| Check | Verified live | Fallback or limit |
| --- | --- | --- |
| ChatGPT / Codex | Plus, 5-hour and weekly use and exact UTC resets | Subscription renewal date is `config-fallback`. Managed refresh is verified in the installed version's source. An actual expiry rollover was outside this read-only check. |
| Gemini / Antigravity | Gemini and third-party pools, each with 5-hour and weekly rows. The Gemini pool had exact reset timestamps. | Third-party resets were epoch sentinels. Plan and renewal were absent from the CLI response. A status-line feed can optionally supply the tier. Renewal is `config-fallback`. Use a local snapshot source. |
| WorkBuddy / CodeBuddy | Plan and totals, seven-day spend, base cycle dates and 60 individual benefit grants, including 41 with a balance | Package listings are undocumented. Use a null expiry if a listing fails or is incomplete. Base-cycle config fallback is optional. |
| Tunnel | Existing `cfd` namespace reached port 22 and received HTTP 200 with the expected body on port 18765 | Configure the origin in the existing tunnel during deployment. The public route and production service remain unverified. |

## ChatGPT / Codex

Ran `codex 0.174.0` over SSH using `codex app-server --listen stdio://`. The client sent `initialize` with `clientInfo`, waited for its reply, sent the `initialized` notification, then called `account/read` with `{"refreshToken":false}` and `account/rateLimits/read`. The server returned valid responses and exited 0. A read-only auth-file mount, an in-memory `CODEX_HOME` and a disabled refresh target kept this probe isolated. Use normal Codex-managed auth for the deployed adapter if the operator approves live refresh writes. [App Server protocol](https://learn.chatgpt.com/docs/app-server)

Redacted fields from the two live replies:

```json
[
  {"id":1,"result":{"account":{"type":"chatgpt","planType":"plus"},"requiresOpenaiAuth":true}},
  {"id":2,"result":{"rateLimits":{"planType":"plus","primary":{"usedPercent":6,"windowDurationMins":300,"resetsAt":1796718780},"secondary":{"usedPercent":56,"windowDurationMins":10080,"resetsAt":1797063459}}}}
]
```

| Window | Used | Remaining | Reset UTC |
| --- | ---: | ---: | --- |
| 5h | 6% | 94% | `2026-12-08T08:33:00Z` |
| Weekly | 56% | 44% | `2026-12-12T08:17:39Z` |

`rateLimitsByLimitId` contained one bucket, `codex`, with the same two windows. Prefer that bucket when present, then fall back to `rateLimits`. Classify windows by duration. The documented wire unit for `resetsAt` is Unix seconds. [Rate-limit field notes](https://learn.chatgpt.com/docs/app-server#6-rate-limits-chatgpt)

**Subscription.** Both replies reported `plus` and neither provided a renewal field. The installed CLI generated its account and rate-limit schemas successfully. Its advertised account methods include identity, quota, usage and workspace reads, with no subscription-renewal read. The integration's renewal field is `config-fallback`, or null when absent from config. The two observed reset timestamps are quota resets.

**Refresh.** The tagged rate-limit handler obtains managed auth through `auth_with_http_client_factory()`, which calls the auth manager's proactive refresh path. It checks for expiry within five minutes, or a last refresh older than eight days when a JWT expiry cannot be read. A successful managed refresh persists updated credentials and reloads auth. Periodic rate-limit reads therefore give the CLI an opportunity to refresh when due. Ordinary reads with a valid credential need no forced refresh. The saved credential was valid during the probe. A real refresh and persistence on this host are unverified. [0.174.0 rate-limit handler](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/app-server/src/request_processors/account_processor.rs#L1136-L1152), [0.174.0 refresh trigger](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/login/src/auth/manager.rs#L3485-L3501), [0.174.0 auth read and persistence](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/login/src/auth/manager.rs#L2549-L2572)

## Gemini / Antigravity

The installed `~/.local/bin/agy` reported **1.5.25**, superseding the brief's 1.5.9. Use **`agy usage --json`** with the existing Google login. Google documents this subcommand from 1.5.22 and the equivalent `agy -p "/usage"` form. Two isolated runs used a fresh in-memory home with only the existing CLI login bound read-only. The final run returned exit 0, empty stderr, `status: "SUCCESS"` and `num_turns: 0`. The quota values differed from the earlier run with the normal home mounted read-only, and no prior quota cache was available in the two fresh homes. This validates the headless live route without a model turn. The first run returned JSON but reported read-only storage warnings on stderr. [Google quota command](https://antigravity.google/docs/cli/commands/usage/)

Selected fields from the last `command.data.groups` response at `03:39:49Z`:

```json
[
  {"name":"Gemini Models","buckets":[
    {"id":"gemini-weekly","window":"weekly","remaining_fraction":0.6159532070159912,"reset_time":"2026-12-13T06:53:06Z"},
    {"id":"gemini-5h","window":"5h","remaining_fraction":0.8066452145576477,"reset_time":"2026-12-08T08:04:16Z"}
  ]},
  {"name":"Claude and GPT models","buckets":[
    {"id":"3p-weekly","window":"weekly","remaining_fraction":1,"reset_time":"1970-01-01T00:00:00Z"},
    {"id":"3p-5h","window":"5h","remaining_fraction":1,"reset_time":"1970-01-01T00:00:00Z"}
  ]}
]
```

Each observed group had a `name`, `description` and `buckets` array. Bucket fields included `id`, `name`, `window`, `remaining_fraction`, `reset_time` and sometimes `description`. The Gemini pool had about **80.66%** remaining on 5h and **61.60%** on weekly. The response grouped Gemini models into a single pool for this account. It exposed no separate Neon, Carbon or Hydrogen balances. Normalize the third-party epoch resets to null. There was no duration field, so the window IDs supply the known durations. There was no tier or subscription renewal field in this command. Google documents an optional `plan_tier` on the interactive status line. Use config for a plan label until that feed is approved and use `config-fallback` for renewal. [Google status-line payload](https://antigravity.google/docs/cli/statusline/)

**Refresh and source choice.** The CLI's file-backed OAuth state includes an access credential, refresh credential and expiry metadata. The access credential was still valid, and the isolated quota runs neither forced a refresh nor exercised persistence. Public reports describe CLI-managed refresh, including a concurrency issue in headless **ACP**. Successful post-expiry refresh for `agy usage --json` on this host remains unverified. Use CLI-managed login with one local writer and an operator sign-in path if it stops working. Keep Google's OAuth handling inside `agy`. The tested command already supplies quota without calling undocumented Cloud Code, language-server or ACP methods. [Antigravity CLI refresh issue](https://github.com/google-antigravity/antigravity-cli/issues/2098)

The Antigravity repository's support response advises manual use of the live quota command and prefers the local status-line feed for consumer OAuth integrations. For this public dashboard, use a local operator refresh or an approved status-line collector, with freshness and stale state visible on the card. A public read must not cause a Google quota request. [Antigravity maintainer guidance](https://github.com/google-antigravity/antigravity-cli/issues/2053)

## WorkBuddy / CodeBuddy

Reused `[REDACTED]` in memory on `[REDACTED]`, including its login parser, strict response checks and ledger paginator. The CodeBuddy CLI login provided the bearer and the required user header from its local auth export. The credential values stayed on the host. All four named POST routes on `https://www.workbuddy.cn/billing/meter/` accepted that login and returned HTTP 200 with API code 0. The two listing routes are undocumented. The published CodexBar request shape identified those routes and two targeted reads verified their behavior with this CodeBuddy login. [WorkBuddy plans and usage](https://www.workbuddy.cn/docs/workbuddy/Usage), [CodexBar billing request reference](https://github.com/steipete/CodexBar/blob/main/docs/workbuddy.md#request-contract)

### Summary and usage

`get-user-resource-summary` accepts `{}`. This is a redacted subset of the live `data` response. Amounts are decimal strings.

```json
{
  "SubscriptionPackageName": "体验版",
  "TotalCredits": "2939.61000055",
  "CreditGroups": [
    {"Kind":"plan_base","CapacityUnit":"credits","CycleTotalCapacity":"500","CycleRemainCapacity":"500","CycleUsedCapacity":"0","TotalCount":1},
    {"Kind":"benefit","CapacityUnit":"credits","CycleTotalCapacity":"3459","CycleRemainCapacity":"2439.61000055","CycleUsedCapacity":"1019.38999945","TotalCount":60}
  ]
}
```

`plan_bonus` and `addon` had zero balances and counts. The two entries in `Packages` matched the base and benefit group aggregates. The summary's group and package objects contained no cycle-end or per-grant expiration fields.

`get-user-request-usage` accepts `startTime`, `endTime`, `pageNum` and `pageSize`, with inclusive local bounds in UTC+08:00. It returned `data.total = 92` and 92 ledger rows on one page (page size 100). The seven-day UTC half-open window was `[2026-12-01T03:35:26Z, 2026-12-08T03:35:26Z)`. Sum of `credit` was **279.65999991**, or **39.95142856 credits/day**. The observed balance divided by that burn rate gives **73.58 days**. Raw rows include request IDs and input-related fields. Only the aggregate is retained here. Use the reference paginator and explicit bounds for seven full 24-hour periods, since the reference CLI defaults to seven calendar dates including a partial current day.

### Base cycle and reward expiries

`get-user-resource-free-packages` and `get-user-resource-paid-packages` accepted `{"PageNumber":1,"PageSize":100,"PackageCodes":[…],"Status":[0,3]}` using the two package codes supplied by the same summary. The free response had `data.TotalCount = 61` and 61 `Accounts` rows. The paid response had `data.TotalCount = 0` and an empty array. Free-package rows supplied `CycleStartTime`, `CycleEndTime`, `DeductionEndTime`, `ExpiredTime` and precise cycle capacities. Matching rows by package code and summing `CycleCapacitySizePrecise`, `CycleCapacityRemainPrecise` and `CycleCapacityUsedPrecise` reproduced the summary for both groups.

| Group | Live listing evidence | Adapter field |
| --- | --- | --- |
| `plan_base` | One row, 500 total and 500 remaining. Cycle `2026-12-01 00:00:00` through `2026-12-31 23:59:59` in billing time. | `cycle_start_at: 2026-11-30T16:00:00Z`, exclusive `reset_at: 2026-12-31T16:00:00Z`, and `reset_source: api`. The observed trial cycle aligns with the December calendar month. Future or paid cycles can differ. |
| `benefit` | 60 grants, 41 with `CycleCapacityRemainPrecise > 0`. All 41 had a future `CycleEndTime`, with 41 different dates/times. The first positive grant's cycle ends at `2026-12-14 00:12:21` in billing time and has **59.61000055** credits remaining. | Earliest inclusive cutoff was `2026-12-13T16:12:21Z`. Publish `nearest_expiry: 2026-12-13T16:12:22Z` using the exclusive cutoff convention. |

The zone-free cycle fields were interpreted in UTC+08:00 and the inclusive cycle end was converted to an exclusive cutoff. For the positive benefit rows, the earliest and latest `DeductionEndTime` agreed with the `CycleEndTime` bounds. `ExpiredTime` was empty on all positive benefit rows, and past values occurred on spent grants. The base row's deduction cutoff was much later than its monthly cycle end. Use `CycleEndTime` for the base cycle and the nearest positive-balance reward cutoff. Publish bonus expiry only after checking listing completeness. The package cutoff evidence verifies the available schedule. The balance immediately after a cutoff was outside the probe. [Cycle-time convention in CodexBar](https://github.com/steipete/CodexBar/blob/main/docs/workbuddy.md#data-shown)

If the undocumented listing becomes unavailable, keep the summary and the seven-day ledger. The bonus expiry becomes `not_available` internally and null or omitted in JSON. The base reset becomes null unless an operator enables the calendar-month fallback. The reference script expects CodeBuddy to own credential renewal. Expired-login recovery was unverified in this run.

## Tunnel reachability

Verified `cfd` running from the expected Cloudflare image on Docker network `dknet`. On `bot`, resolved the container PID through a narrow Docker inspect format and ran the client with `nsenter --target <pid> --net`, entering the actual container network namespace without requiring a shell or tools in the image. TCP to the existing origin SSH port returned an SSH banner. Port **18765** initially had no listener. A temporary one-request listener bound to the origin's LAN interface, served `GET /__quota_probe` as HTTP 200, and exited. The client verified the exact response body and the listener confirmed receipt of that request.

**Recommended deployment port** `18765`  
**Cloudflare Tunnel origin URL** `http://[REDACTED]:18765`

The test verifies network-namespace-to-origin HTTP on the intended port. Cloudflare ingress and the public hostname require Phase 2 deployment and a separate end-to-end check.

## Probe diagnostics and Phase 1 decisions

- The first SSH attempt per host failed during hostname resolution with `No such host is known`. Direct-address SSH succeeded with the existing host-key aliases and strict host-key verification. No host keys were added.
- Confirm Gemini's local snapshot source and whether the public card includes the third-party pool with unknown reset timestamps. The draft defaults to an operator refresh and the Gemini pool alone. Confirm approved use of each CLI's managed login before deployment.
- Supply ChatGPT and Gemini renewal dates if they should appear publicly. Keep the WorkBuddy calendar fallback off unless the operator confirms the billing-calendar rule should apply when the listing is unavailable.
- Freeze the draft field names and time semantics before implementation. The origin port passed the network check. The dashboard-managed public route remains a deployment step.
