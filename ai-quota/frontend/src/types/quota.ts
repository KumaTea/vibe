export type DisplayMode = 'quota' | 'speed' | 'usage';

export type ThemePreference = 'system' | 'light' | 'dark';

export type PacingState = 'ready' | 'resetting' | 'unavailable';

export interface PacingInfo {
  state: PacingState;
  remaining_time_pct: number | null;
  ratio: number | null;
  bar_pct: number | null;
}

export interface SubscriptionInfo {
  plan_name: string | null;
  renewal_date: string | null;
  renewal_source: 'api' | 'config' | 'unknown';
}

export interface QuotaWindow {
  id: '5h' | 'weekly';
  label: string;
  remaining_pct: number | null;
  used_pct: number | null;
  reset_at: string | null;
  window_seconds: number | null;
  pacing: PacingInfo;
}

export interface WindowedProvider {
  id: 'chatgpt' | 'gemini';
  name: string;
  status: 'ok' | 'stale' | 'error';
  fetched_at: string | null;
  expires_at: string | null;
  refreshing: boolean;
  stale: boolean;
  error_message: string | null;
  subscription: SubscriptionInfo;
  windows: QuotaWindow[];
}

export interface ClaudeProvider {
  id: 'claude';
  name: string;
  status: 'banned';
  fetched_at: null;
  expires_at: null;
  refreshing: false;
  stale: false;
  error_message: string | null;
  error_title: string;
  error_description: string;
}

export interface WorkBuddyBaseMonthly {
  quota: number;
  remaining: number;
  used: number;
  cycle_start_at: string | null;
  reset_source: 'api' | 'config' | 'unknown';
  remaining_pct: number | null;
  used_pct: number | null;
  reset_at: string | null;
  window_seconds: number | null;
  pacing: PacingInfo;
}

export interface WorkBuddyBonusCredits {
  remaining: number;
  used: number;
  grant_count: number;
  active_grant_count: number | null;
  varying_expiry: true;
  nearest_expiry: string | null;
  nearest_expiry_credits: number | null;
}

export interface WorkBuddyUsage7d {
  total_credits: number;
  daily_avg_credits: number;
  estimated_days_remaining: number | null;
  fetched_at: string;
  expires_at: string;
  window_start_at: string;
  window_end_at: string;
  stale: boolean;
}

export interface WorkBuddyProvider {
  id: 'workbuddy';
  name: string;
  status: 'ok' | 'stale' | 'error';
  fetched_at: string | null;
  expires_at: string | null;
  refreshing: boolean;
  stale: boolean;
  error_message: string | null;
  total_remaining_credits: number | null;
  plan_name: string | null;
  base_monthly: WorkBuddyBaseMonthly | null;
  bonus_credits: WorkBuddyBonusCredits | null;
  usage_7d: WorkBuddyUsage7d | null;
  usage_refreshing: boolean;
}

export interface CacheMetadata {
  refreshing: boolean;
  next_refresh_at: string | null;
  ttls: {
    chatgpt: number;
    gemini: number;
    workbuddy: number;
    workbuddy_usage: number;
  };
}

export interface QuotaResponse {
  generated_at: string;
  cache: CacheMetadata;
  providers: {
    chatgpt: WindowedProvider;
    gemini: WindowedProvider;
    claude: ClaudeProvider;
    workbuddy: WorkBuddyProvider;
  };
}

export interface DailyUsagePoint {
  date: string;
  value: number;
}

export interface UsageSummaryStats {
  lifetime_total: number | null;
  peak_daily: number | null;
  current_streak_days: number | null;
  longest_streak_days: number | null;
}

export interface ActiveUsageProvider {
  id: 'chatgpt' | 'gemini' | 'workbuddy';
  name: string;
  status: 'ok' | 'stale' | 'error';
  unit: 'tokens' | 'credits';
  source?: 'local_sync' | 'api';
  fetched_at: string | null;
  expires_at: string | null;
  refreshing: boolean;
  stale: boolean;
  error_message: string | null;
  daily: DailyUsagePoint[];
  summary?: UsageSummaryStats | null;
  coverage_start?: string | null;
}

export interface GeminiUnsupportedUsageProvider {
  id: 'gemini';
  name: string;
  status: 'unsupported';
  unit: 'tokens';
  source?: 'unsupported';
  fetched_at: null;
  expires_at: null;
  refreshing: false;
  stale: false;
  error_message: null;
  unsupported_title: string;
  unsupported_description: string;
  daily: DailyUsagePoint[];
}

export type GeminiUsageProvider = ActiveUsageProvider | GeminiUnsupportedUsageProvider;

export interface ClaudeUsageProvider {
  id: 'claude';
  name: string;
  status: 'banned';
  unit: 'tokens';
  fetched_at: null;
  expires_at: null;
  refreshing: false;
  stale: false;
  error_message: string | null;
  error_title: string;
  error_description: string;
  daily: DailyUsagePoint[];
}

export interface UsageResponse {
  generated_at: string;
  window: {
    timezone: string;
    end_date: string;
    card_days: number;
    summary_days: number;
  };
  cache: {
    refreshing: boolean;
    next_refresh_at: string | null;
    ttls: {
      chatgpt: number;
      workbuddy: number;
    };
  };
  providers: {
    chatgpt: ActiveUsageProvider;
    gemini: GeminiUsageProvider;
    claude: ClaudeUsageProvider;
    workbuddy: ActiveUsageProvider;
  };
}
