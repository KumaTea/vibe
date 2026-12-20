import type { DisplayMode, PacingInfo } from '../types/quota';
import {
  clamp,
  computeLivePacing,
  formatCountdown,
  formatLocalDateTime,
  formatPacePct,
  formatPct,
  pacingTone,
  pacingVerdict,
  quotaTone,
} from '../lib/pacing';

interface QuotaBarProps {
  label: string;
  mode: DisplayMode;
  remainingPct: number | null;
  resetAt: string | null;
  windowSeconds: number | null;
  fallbackPacing?: PacingInfo;
  nowMs: number;
  rightMetaOverride?: string;
}

export function QuotaBar({
  label,
  mode,
  remainingPct,
  resetAt,
  windowSeconds,
  fallbackPacing,
  nowMs,
  rightMetaOverride,
}: QuotaBarProps) {
  const livePacing = computeLivePacing(
    remainingPct,
    resetAt,
    windowSeconds,
    nowMs,
    fallbackPacing
  );

  const isSpeed = mode === 'speed';

  let fillPct = 0;
  let tone = quotaTone(remainingPct);
  let headlineValue = formatPct(remainingPct, 1);
  let verdictBadge: string | null = null;
  let subRight = rightMetaOverride ?? (resetAt ? formatLocalDateTime(resetAt) : '—');
  let subLeft = formatCountdown(resetAt, nowMs);

  if (!isSpeed) {
    fillPct = remainingPct !== null ? clamp(remainingPct, 0, 100) : 0;
  } else {
    tone = pacingTone(livePacing);
    fillPct = livePacing.bar_pct !== null ? clamp(livePacing.bar_pct, 0, 100) : 0;
    verdictBadge = pacingVerdict(livePacing);

    if (livePacing.state === 'resetting') {
      headlineValue = '重置中';
      subLeft = '周期已到，等待下一次刷新';
    } else if (livePacing.state === 'unavailable') {
      headlineValue = '—';
      subLeft = '缺少重置时间，无法计算节奏';
    } else {
      headlineValue = formatPacePct(livePacing.ratio);
      const timeLeftPct = formatPct(livePacing.remaining_time_pct, 0);
      const quotaLeftPct = formatPct(remainingPct, 0);
      if ((livePacing.ratio ?? 0) >= 1) {
        subLeft = `余量 ${quotaLeftPct} / 剩余时间 ${timeLeftPct} · 重置前不会用完`;
      } else {
        subLeft = `余量 ${quotaLeftPct} / 剩余时间 ${timeLeftPct} · ${formatCountdown(resetAt, nowMs)}`;
      }
    }
  }

  const isCappedOverflow = isSpeed && livePacing.state === 'ready' && (livePacing.ratio ?? 0) > 1;

  return (
    <div className="meter-block">
      <div className="meter-header">
        <span className="meter-label">{label}</span>
        <div className="meter-values">
          {isSpeed && verdictBadge && (
            <span className={`verdict-chip tone-${tone}`}>{verdictBadge}</span>
          )}
          <span className={`meter-number tabular-nums tone-text-${tone}`}>
            {headlineValue}
          </span>
        </div>
      </div>

      <div
        className="meter-track"
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(fillPct)}
      >
        <div
          className={`meter-fill tone-bg-${tone} ${isCappedOverflow ? 'is-capped' : ''}`}
          style={{ width: `${fillPct}%` }}
        />
      </div>

      <div className="meter-sub">
        <span className="meter-sub-left">{subLeft}</span>
        <span className="meter-sub-right tabular-nums">{subRight}</span>
      </div>
    </div>
  );
}
