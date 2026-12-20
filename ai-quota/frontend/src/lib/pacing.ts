import type { PacingInfo } from '../types/quota';

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

/**
 * Shared Usage-Speed (pacing) calculation matching plan/api-contract.md §5.
 * Recomputed live in the browser so countdowns and pacing stay accurate between refreshes.
 */
export function computeLivePacing(
  remainingPct: number | null,
  resetAt: string | null,
  windowSeconds: number | null,
  nowMs: number,
  fallback?: PacingInfo
): PacingInfo {
  if (
    remainingPct === null ||
    !Number.isFinite(remainingPct) ||
    !resetAt ||
    windowSeconds === null ||
    !Number.isFinite(windowSeconds) ||
    windowSeconds <= 0
  ) {
    return fallback ?? {
      state: 'unavailable',
      remaining_time_pct: null,
      ratio: null,
      bar_pct: null,
    };
  }

  const resetMs = Date.parse(resetAt);
  if (!Number.isFinite(resetMs)) {
    return {
      state: 'unavailable',
      remaining_time_pct: null,
      ratio: null,
      bar_pct: null,
    };
  }

  const remainingSec = (resetMs - nowMs) / 1000;
  if (remainingSec <= 0) {
    return {
      state: 'resetting',
      remaining_time_pct: 0,
      ratio: null,
      bar_pct: 100,
    };
  }

  const remainingTimePct = 100 * clamp(remainingSec / windowSeconds, 0, 1);
  if (remainingTimePct <= 0) {
    return {
      state: 'resetting',
      remaining_time_pct: 0,
      ratio: null,
      bar_pct: 100,
    };
  }

  const ratio = clamp(remainingPct, 0, 100) / remainingTimePct;
  const barPct = Math.min(100, 100 * ratio);

  return {
    state: 'ready',
    remaining_time_pct: remainingTimePct,
    ratio,
    bar_pct: barPct,
  };
}

export type Tone = 'ample' | 'steady' | 'warn' | 'danger' | 'neutral';

export function quotaTone(remainingPct: number | null): Tone {
  if (remainingPct === null) return 'neutral';
  if (remainingPct >= 50) return 'ample';
  if (remainingPct >= 20) return 'warn';
  return 'danger';
}

export function pacingTone(pacing: PacingInfo): Tone {
  if (pacing.state === 'unavailable') return 'neutral';
  if (pacing.state === 'resetting') return 'ample';
  if (pacing.ratio === null) return 'neutral';
  if (pacing.ratio >= 1.0) return 'ample';
  if (pacing.ratio >= 0.7) return 'steady';
  if (pacing.ratio >= 0.4) return 'warn';
  return 'danger';
}

export function pacingVerdict(pacing: PacingInfo): string {
  if (pacing.state === 'resetting') return '即将重置';
  if (pacing.state === 'unavailable' || pacing.ratio === null) return '暂无数据';
  if (pacing.ratio >= 1.0) return '充裕';
  if (pacing.ratio >= 0.7) return '稳健';
  if (pacing.ratio >= 0.4) return '偏快';
  return '紧张';
}

export function formatPct(value: number | null, digits = 0): string {
  if (value === null || !Number.isFinite(value)) return '—';
  const rounded = Number(value.toFixed(digits));
  return `${rounded}%`;
}

export function formatPacePct(ratio: number | null): string {
  if (ratio === null || !Number.isFinite(ratio)) return '—';
  const pct = Math.round(ratio * 100);
  return `${new Intl.NumberFormat('zh-CN').format(pct)}%`;
}

export function formatCredits(value: number | null, maxDigits = 1): string {
  if (value === null || !Number.isFinite(value)) return '—';
  return new Intl.NumberFormat('zh-CN', {
    minimumFractionDigits: 0,
    maximumFractionDigits: maxDigits,
  }).format(value);
}

export function formatCountdown(targetIso: string | null, nowMs: number): string {
  if (!targetIso) return '未知重置时间';
  const targetMs = Date.parse(targetIso);
  if (!Number.isFinite(targetMs)) return '未知重置时间';
  const diffSec = Math.floor((targetMs - nowMs) / 1000);
  if (diffSec <= 0) return '即将重置';

  const days = Math.floor(diffSec / 86400);
  const hours = Math.floor((diffSec % 86400) / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);

  if (days > 0) {
    return `${days}天 ${hours}小时后重置`;
  }
  if (hours > 0) {
    return `${hours}小时 ${mins}分后重置`;
  }
  return `${Math.max(1, mins)}分钟后重置`;
}

export function formatLocalDateTime(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  const now = new Date();
  const sameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate();

  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  if (sameDay) {
    return `今日 ${hh}:${mm}`;
  }
  const mo = String(d.getMonth() + 1).padStart(2, '0');
  const da = String(d.getDate()).padStart(2, '0');
  return `${mo}-${da} ${hh}:${mm}`;
}

export function formatShortDate(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  const mo = String(d.getMonth() + 1).padStart(2, '0');
  const da = String(d.getDate()).padStart(2, '0');
  return `${mo}-${da}`;
}

export function formatRelativeAge(iso: string | null, nowMs: number): string {
  if (!iso) return '尚未同步';
  const ts = Date.parse(iso);
  if (!Number.isFinite(ts)) return '尚未同步';
  const diffSec = Math.max(0, Math.floor((nowMs - ts) / 1000));
  if (diffSec < 60) return '刚刚更新';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前更新`;
  const hours = Math.floor(diffSec / 3600);
  if (hours < 24) return `${hours} 小时前更新`;
  return `${Math.floor(hours / 24)} 天前更新`;
}

export function daysUntilCalendarDate(dateStr: string | null, nowMs: number): number | null {
  if (!dateStr) return null;
  const parts = dateStr.split('-').map(Number);
  if (parts.length !== 3 || parts.some((n) => !Number.isFinite(n))) return null;
  const [y, m, d] = parts;
  const now = new Date(nowMs);
  const todayUtc = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const targetUtc = Date.UTC(y, m - 1, d);
  return Math.round((targetUtc - todayUtc) / 86400000);
}
