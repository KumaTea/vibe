import type { QuotaResponse, UsageResponse } from '../types/quota';
import { computeLivePacing } from './pacing';
import { buildDateRange } from './usage';

/**
 * Mock fixtures strictly matching plan/api-contract.md and Phase 0 real probe shapes.
 * Used only when `?mock=1` or `?mock=edge` is explicitly requested (or in local preview
 * when no backend is running on dev server).
 */
export function buildMockQuota(variant: 'live-sample' | 'edge' = 'live-sample'): QuotaResponse {
  const now = Date.now();
  const iso = (offsetSec: number) => new Date(now + offsetSec * 1000).toISOString();

  if (variant === 'edge') {
    const cg5hReset = iso(3600); // 1h left out of 5h (20% time) -> 85% left => 425% (>100% clamped)
    const cgWeekReset = iso(3.5 * 86400); // 50% time -> 24% left => 48% (fast burn!)
    const gem5hReset = iso(-15); // resetting!
    const gemWeekReset = iso(4 * 86400); // 57% time -> 45% left => 79% (steady)
    const wbReset = iso(18 * 86400);
    const wbStart = iso(-13 * 86400);
    const wbWindow = 31 * 86400;

    return {
      generated_at: iso(0),
      cache: {
        refreshing: true,
        next_refresh_at: iso(240),
        ttls: { chatgpt: 900, gemini: 1800, workbuddy: 900, workbuddy_usage: 1800 },
      },
      providers: {
        chatgpt: {
          id: 'chatgpt',
          name: 'ChatGPT',
          status: 'ok',
          fetched_at: iso(-90),
          expires_at: iso(210),
          refreshing: false,
          stale: false,
          error_message: null,
          subscription: { plan_name: 'Plus', renewal_date: '2026-12-22', renewal_source: 'config' },
          windows: [
            {
              id: '5h',
              label: '5 小时额度',
              remaining_pct: 85,
              used_pct: 15,
              reset_at: cg5hReset,
              window_seconds: 18000,
              pacing: computeLivePacing(85, cg5hReset, 18000, now),
            },
            {
              id: 'weekly',
              label: '周额度',
              remaining_pct: 24,
              used_pct: 76,
              reset_at: cgWeekReset,
              window_seconds: 604800,
              pacing: computeLivePacing(24, cgWeekReset, 604800, now),
            },
          ],
        },
        gemini: {
          id: 'gemini',
          name: 'Gemini',
          status: 'stale',
          fetched_at: iso(-820),
          expires_at: iso(-220),
          refreshing: true,
          stale: true,
          error_message: 'Quota temporarily unavailable.',
          subscription: { plan_name: 'AI Pro', renewal_date: '2026-12-28', renewal_source: 'config' },
          windows: [
            {
              id: '5h',
              label: '5 小时额度',
              remaining_pct: 12,
              used_pct: 88,
              reset_at: gem5hReset,
              window_seconds: 18000,
              pacing: computeLivePacing(12, gem5hReset, 18000, now),
            },
            {
              id: 'weekly',
              label: '周额度',
              remaining_pct: 45,
              used_pct: 55,
              reset_at: gemWeekReset,
              window_seconds: 604800,
              pacing: computeLivePacing(45, gemWeekReset, 604800, now),
            },
          ],
        },
        claude: {
          id: 'claude',
          name: 'Claude',
          status: 'banned',
          fetched_at: null,
          expires_at: null,
          refreshing: false,
          stale: false,
          error_message: '账号已被封禁',
          error_title: '账号已被封禁',
          error_description: '当前 Claude 账号已停用，无法获取额度信息。',
        },
        workbuddy: {
          id: 'workbuddy',
          name: 'WorkBuddy',
          status: 'ok',
          fetched_at: iso(-45),
          expires_at: iso(255),
          refreshing: false,
          stale: false,
          error_message: null,
          total_remaining_credits: 2939.61,
          plan_name: '体验版',
          base_monthly: {
            quota: 500,
            remaining: 210,
            used: 290,
            cycle_start_at: wbStart,
            reset_source: 'api',
            remaining_pct: 42,
            used_pct: 58,
            reset_at: wbReset,
            window_seconds: wbWindow,
            pacing: computeLivePacing(42, wbReset, wbWindow, now),
          },
          bonus_credits: {
            remaining: 2729.61,
            used: 729.39,
            grant_count: 60,
            active_grant_count: 41,
            varying_expiry: true,
            nearest_expiry: iso(5 * 86400),
            nearest_expiry_credits: 59.61,
          },
          usage_7d: {
            total_credits: 0,
            daily_avg_credits: 0,
            estimated_days_remaining: null,
            fetched_at: iso(-600),
            expires_at: iso(1200),
            window_start_at: iso(-7 * 86400),
            window_end_at: iso(-600),
            stale: false,
          },
          usage_refreshing: false,
        },
      },
    };
  }

  // Default: mirrors actual Phase 0 probe snapshot
  const cg5hReset = iso(4 * 3600 + 53 * 60);
  const cgWeekReset = iso(4 * 86400 + 4 * 3600 + 40 * 60);
  const gem5hReset = iso(4 * 3600 + 24 * 60);
  const gemWeekReset = iso(5 * 86400 + 3 * 3600 + 13 * 60);
  const wbStart = iso(-7 * 86400 - 16 * 3600);
  const wbReset = iso(23 * 86400 + 8 * 3600);
  const wbWindow = 31 * 86400;

  return {
    generated_at: iso(0),
    cache: {
      refreshing: false,
      next_refresh_at: iso(240),
      ttls: { chatgpt: 300, gemini: 600, workbuddy: 300, workbuddy_usage: 1800 },
    },
    providers: {
      chatgpt: {
        id: 'chatgpt',
        name: 'ChatGPT',
        status: 'ok',
        fetched_at: iso(-60),
        expires_at: iso(240),
        refreshing: false,
        stale: false,
        error_message: null,
        subscription: { plan_name: 'Plus', renewal_date: '2026-12-22', renewal_source: 'config' },
        windows: [
          {
            id: '5h',
            label: '5 小时额度',
            remaining_pct: 94,
            used_pct: 6,
            reset_at: cg5hReset,
            window_seconds: 18000,
            pacing: computeLivePacing(94, cg5hReset, 18000, now),
          },
          {
            id: 'weekly',
            label: '周额度',
            remaining_pct: 44,
            used_pct: 56,
            reset_at: cgWeekReset,
            window_seconds: 604800,
            pacing: computeLivePacing(44, cgWeekReset, 604800, now),
          },
        ],
      },
      gemini: {
        id: 'gemini',
        name: 'Gemini',
        status: 'ok',
        fetched_at: iso(-120),
        expires_at: iso(480),
        refreshing: false,
        stale: false,
        error_message: null,
        subscription: { plan_name: 'AI Pro', renewal_date: '2026-12-28', renewal_source: 'config' },
        windows: [
          {
            id: '5h',
            label: '5 小时额度',
            remaining_pct: 80.66,
            used_pct: 19.34,
            reset_at: gem5hReset,
            window_seconds: 18000,
            pacing: computeLivePacing(80.66, gem5hReset, 18000, now),
          },
          {
            id: 'weekly',
            label: '周额度',
            remaining_pct: 61.6,
            used_pct: 38.4,
            reset_at: gemWeekReset,
            window_seconds: 604800,
            pacing: computeLivePacing(61.6, gemWeekReset, 604800, now),
          },
        ],
      },
      claude: {
        id: 'claude',
        name: 'Claude',
        status: 'banned',
        fetched_at: null,
        expires_at: null,
        refreshing: false,
        stale: false,
        error_message: '账号已被封禁',
        error_title: '账号已被封禁',
        error_description: '当前 Claude 账号已停用，无法获取额度信息。',
      },
      workbuddy: {
        id: 'workbuddy',
        name: 'WorkBuddy',
        status: 'ok',
        fetched_at: iso(-55),
        expires_at: iso(245),
        refreshing: false,
        stale: false,
        error_message: null,
        total_remaining_credits: 2939.61,
        plan_name: '体验版',
        base_monthly: {
          quota: 500,
          remaining: 500,
          used: 0,
          cycle_start_at: wbStart,
          reset_source: 'api',
          remaining_pct: 100,
          used_pct: 0,
          reset_at: wbReset,
          window_seconds: wbWindow,
          pacing: computeLivePacing(100, wbReset, wbWindow, now),
        },
        bonus_credits: {
          remaining: 2439.61,
          used: 1019.39,
          grant_count: 60,
          active_grant_count: 41,
          varying_expiry: true,
          nearest_expiry: iso(5 * 86400 + 8 * 3600),
          nearest_expiry_credits: 59.61,
        },
        usage_7d: {
          total_credits: 279.66,
          daily_avg_credits: 39.95,
          estimated_days_remaining: 73.58,
          fetched_at: iso(-420),
          expires_at: iso(1380),
          window_start_at: iso(-7 * 86400),
          window_end_at: iso(-420),
          stale: false,
        },
        usage_refreshing: false,
      },
    },
  };
}

export function buildMockUsage(): UsageResponse {
  const now = new Date();
  const iso = (offsetSec: number) => new Date(now.getTime() + offsetSec * 1000).toISOString();
  const endDate = now.toISOString().slice(0, 10);
  const dates = buildDateRange(endDate, 365);

  const chatgptDaily = dates
    .map((date, i) => {
      const wave = (i * 17 + 5) % 11;
      if (wave < 4) return null;
      const tokens =
        i === dates.length - 6
          ? 98_400_000
          : Math.round(((wave - 3) * 2_800_000) + ((i * 733_123) % 4_500_000));
      return { date, value: tokens };
    })
    .filter((x): x is { date: string; value: number } => x !== null);

  const workbuddyDaily = dates
    .map((date, i) => {
      if (i < 290) return null;
      const wave = (i * 13 + 3) % 9;
      if (wave < 3) return null;
      const credits = Number((((wave - 2) * 22.5) + ((i * 19) % 35)).toFixed(2));
      return { date, value: credits };
    })
    .filter((x): x is { date: string; value: number } => x !== null);

  return {
    generated_at: iso(0),
    window: {
      timezone: 'Asia/Shanghai',
      end_date: endDate,
      card_days: 30,
      summary_days: 365,
    },
    cache: {
      refreshing: false,
      next_refresh_at: iso(86400),
      ttls: { chatgpt: 86400, workbuddy: 86400 },
    },
    providers: {
      chatgpt: {
        id: 'chatgpt',
        name: 'ChatGPT',
        status: 'ok',
        unit: 'tokens',
        fetched_at: iso(-1800),
        expires_at: iso(84600),
        refreshing: false,
        stale: false,
        error_message: null,
        daily: chatgptDaily,
        summary: {
          lifetime_total: 826_414_638,
          peak_daily: 101_871_016,
          current_streak_days: 4,
          longest_streak_days: 17,
        },
      },
      gemini: {
        id: 'gemini',
        name: 'Gemini',
        status: 'unsupported',
        unit: 'tokens',
        fetched_at: null,
        expires_at: null,
        refreshing: false,
        stale: false,
        error_message: null,
        unsupported_title: '暂不支持历史用量查询',
        unsupported_description:
          'Antigravity 官方 CLI（/usage）仅返回当前剩余额度，暂未提供账号级每日 token 历史接口。',
        daily: [],
      },
      claude: {
        id: 'claude',
        name: 'Claude',
        status: 'banned',
        unit: 'tokens',
        fetched_at: null,
        expires_at: null,
        refreshing: false,
        stale: false,
        error_message: '账号已被封禁',
        error_title: '账号已被封禁',
        error_description: '当前 Claude 账号已停用，无法获取额度信息。',
        daily: [],
      },
      workbuddy: {
        id: 'workbuddy',
        name: 'WorkBuddy',
        status: 'ok',
        unit: 'credits',
        fetched_at: iso(-1800),
        expires_at: iso(84600),
        refreshing: false,
        stale: false,
        error_message: null,
        coverage_start: dates[0],
        daily: workbuddyDaily,
      },
    },
  };
}
