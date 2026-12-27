import type { DailyUsagePoint } from '../types/quota';
import { formatCredits } from './pacing';

export type IntensityLevel = 0 | 1 | 2 | 3 | 4;

export interface CalendarCell {
  date: string;
  weekday: number; // 0 = Mon .. 6 = Sun
}

export interface CalendarGrid {
  weeks: (CalendarCell | null)[][]; // [col][row 0..6]
  monthLabels: { col: number; label: string }[];
}

export interface CombinedDayPoint {
  date: string;
  combinedScore: number;
  level: IntensityLevel;
  chatgptRaw: number;
  chatgptNorm: number;
  geminiRaw: number;
  geminiNorm: number;
  claudeRaw: number;
  claudeNorm: number;
  workbuddyRaw: number;
  workbuddyNorm: number;
}

export interface CombinedUsageResult {
  days: CombinedDayPoint[];
  chatgptP90: number | null;
  geminiP90: number | null;
  claudeP90: number | null;
  workbuddyP90: number | null;
  activeDays: number;
  totalDays: number;
}

const WEEKDAY_ZH = ['周一', '周二', '周三', '周四', '周五', '周六', '周日'];

function parseUtcDate(dateStr: string): Date {
  const [y, m, d] = dateStr.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d));
}

function formatUtcDate(date: Date): string {
  const y = date.getUTCFullYear();
  const m = String(date.getUTCMonth() + 1).padStart(2, '0');
  const d = String(date.getUTCDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

/** 0 = Mon .. 6 = Sun */
export function weekdayIndex(dateStr: string): number {
  const jsDay = parseUtcDate(dateStr).getUTCDay(); // 0=Sun..6=Sat
  return (jsDay + 6) % 7;
}

export function formatWeekday(dateStr: string): string {
  return WEEKDAY_ZH[weekdayIndex(dateStr)] ?? '';
}

export function buildDateRange(endDateStr: string, days: number): string[] {
  const end = parseUtcDate(endDateStr);
  const result: string[] = [];
  for (let i = days - 1; i >= 0; i--) {
    const cur = new Date(end.getTime() - i * 86400000);
    result.push(formatUtcDate(cur));
  }
  return result;
}

export function buildCalendarGrid(dates: string[], minMonthColGap = 2): CalendarGrid {
  if (dates.length === 0) {
    return { weeks: [], monthLabels: [] };
  }
  const weeks: (CalendarCell | null)[][] = [];
  const firstPad = weekdayIndex(dates[0]);
  let currentWeek: (CalendarCell | null)[] = Array(firstPad).fill(null);

  for (const d of dates) {
    const wd = weekdayIndex(d);
    if (wd === 0 && currentWeek.length > 0) {
      while (currentWeek.length < 7) currentWeek.push(null);
      weeks.push(currentWeek);
      currentWeek = [];
    }
    currentWeek.push({ date: d, weekday: wd });
  }
  if (currentWeek.length > 0) {
    while (currentWeek.length < 7) currentWeek.push(null);
    weeks.push(currentWeek);
  }

  const monthLabels: { col: number; label: string }[] = [];
  let lastMonth = -1;
  for (let col = 0; col < weeks.length; col++) {
    const firstValid = weeks[col].find((c): c is CalendarCell => c !== null);
    if (!firstValid) continue;
    const month = Number(firstValid.date.slice(5, 7));
    if (month !== lastMonth) {
      if (monthLabels.length === 0 || col - monthLabels[monthLabels.length - 1].col >= minMonthColGap) {
        monthLabels.push({ col, label: `${month}月` });
      }
      lastMonth = month;
    }
  }

  return { weeks, monthLabels };
}

export function percentile(sortedAsc: number[], p: number): number {
  if (sortedAsc.length === 0) return 0;
  if (sortedAsc.length === 1) return sortedAsc[0];
  const idx = (sortedAsc.length - 1) * p;
  const lo = Math.floor(idx);
  const hi = Math.ceil(idx);
  if (lo === hi) return sortedAsc[lo];
  const weight = idx - lo;
  return sortedAsc[lo] * (1 - weight) + sortedAsc[hi] * weight;
}

export function assignIntensityLevels(values: number[]): IntensityLevel[] {
  const positives = values.filter((v) => v > 0).sort((a, b) => a - b);
  if (positives.length === 0) {
    return values.map(() => 0);
  }
  const minVal = positives[0];
  const maxVal = positives[positives.length - 1];
  if (minVal === maxVal) {
    return values.map((v) => (v > 0 ? 3 : 0));
  }
  const p25 = percentile(positives, 0.25);
  const p50 = percentile(positives, 0.5);
  const p75 = percentile(positives, 0.75);

  return values.map((v) => {
    if (v <= 0) return 0;
    if (v <= p25) return 1;
    if (v <= p50) return 2;
    if (v <= p75) return 3;
    return 4;
  });
}

export function toDailyMap(points: DailyUsagePoint[]): Map<string, number> {
  const map = new Map<string, number>();
  for (const pt of points) {
    if (pt.value > 0) {
      map.set(pt.date, (map.get(pt.date) ?? 0) + pt.value);
    }
  }
  return map;
}

const MAX_PROVIDER_NORM = 1.5;

export function computeCombinedUsage(
  endDateStr: string,
  daysCount: number,
  chatgptPoints: DailyUsagePoint[],
  geminiPoints: DailyUsagePoint[],
  claudePoints: DailyUsagePoint[],
  workbuddyPoints: DailyUsagePoint[],
): CombinedUsageResult {
  const dates = buildDateRange(endDateStr, daysCount);
  const cgMap = toDailyMap(chatgptPoints);
  const gemMap = toDailyMap(geminiPoints);
  const clMap = toDailyMap(claudePoints);
  const wbMap = toDailyMap(workbuddyPoints);

  const cgPos = dates.map((d) => cgMap.get(d) ?? 0).filter((v) => v > 0).sort((a, b) => a - b);
  const gemPos = dates.map((d) => gemMap.get(d) ?? 0).filter((v) => v > 0).sort((a, b) => a - b);
  const clPos = dates.map((d) => clMap.get(d) ?? 0).filter((v) => v > 0).sort((a, b) => a - b);
  const wbPos = dates.map((d) => wbMap.get(d) ?? 0).filter((v) => v > 0).sort((a, b) => a - b);

  const chatgptP90 = cgPos.length > 0 ? percentile(cgPos, 0.9) : null;
  const geminiP90 = gemPos.length > 0 ? percentile(gemPos, 0.9) : null;
  const claudeP90 = clPos.length > 0 ? percentile(clPos, 0.9) : null;
  const workbuddyP90 = wbPos.length > 0 ? percentile(wbPos, 0.9) : null;

  const rawRows = dates.map((date) => {
    const chatgptRaw = cgMap.get(date) ?? 0;
    const geminiRaw = gemMap.get(date) ?? 0;
    const claudeRaw = clMap.get(date) ?? 0;
    const workbuddyRaw = wbMap.get(date) ?? 0;
    const chatgptNorm =
      chatgptP90 && chatgptP90 > 0 ? Math.min(chatgptRaw / chatgptP90, MAX_PROVIDER_NORM) : 0;
    const geminiNorm =
      geminiP90 && geminiP90 > 0 ? Math.min(geminiRaw / geminiP90, MAX_PROVIDER_NORM) : 0;
    const claudeNorm =
      claudeP90 && claudeP90 > 0 ? Math.min(claudeRaw / claudeP90, MAX_PROVIDER_NORM) : 0;
    const workbuddyNorm =
      workbuddyP90 && workbuddyP90 > 0 ? Math.min(workbuddyRaw / workbuddyP90, MAX_PROVIDER_NORM) : 0;
    const combinedScore = chatgptNorm + geminiNorm + claudeNorm + workbuddyNorm;
    return {
      date,
      combinedScore,
      chatgptRaw,
      chatgptNorm,
      geminiRaw,
      geminiNorm,
      claudeRaw,
      claudeNorm,
      workbuddyRaw,
      workbuddyNorm,
    };
  });

  const levels = assignIntensityLevels(rawRows.map((r) => r.combinedScore));
  const days: CombinedDayPoint[] = rawRows.map((r, i) => ({
    ...r,
    level: levels[i],
  }));

  const activeDays = days.filter((d) => d.combinedScore > 0).length;
  return { days, chatgptP90, geminiP90, claudeP90, workbuddyP90, activeDays, totalDays: dates.length };
}

export function formatTokensCompact(value: number): string {
  if (!Number.isFinite(value) || value <= 0) return '0';
  if (value >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)}B`;
  if (value >= 100_000_000) return `${(value / 1_000_000).toFixed(0)}M`;
  if (value >= 10_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
  if (value >= 100_000) return `${(value / 1_000).toFixed(0)}K`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`;
  return new Intl.NumberFormat('zh-CN').format(Math.round(value));
}

export function formatUsageCompact(value: number, unit: 'tokens' | 'credits'): string {
  if (unit === 'tokens') return formatTokensCompact(value);
  return formatCredits(value, 1);
}

export function formatUsageExact(value: number, unit: 'tokens' | 'credits'): string {
  if (unit === 'tokens') {
    if (value <= 0) return '0 tokens';
    return `${new Intl.NumberFormat('zh-CN').format(Math.round(value))} tokens`;
  }
  if (value <= 0) return '0 credits';
  return `${formatCredits(value, 2)} credits`;
}
