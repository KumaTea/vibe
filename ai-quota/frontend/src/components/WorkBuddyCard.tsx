import type { DisplayMode, PacingInfo, WorkBuddyProvider, WorkBuddyUsage7d } from '../types/quota';
import {
  clamp,
  formatCredits,
  formatPacePct,
  formatRelativeAge,
  formatShortDate,
  pacingTone,
  pacingVerdict,
  quotaTone,
} from '../lib/pacing';
import { WorkBuddyIcon } from './Icons';
import { QuotaBar } from './QuotaBar';

interface WorkBuddyCardProps {
  provider: WorkBuddyProvider;
  mode: DisplayMode;
  nowMs: number;
}

export function WorkBuddyCard({ provider, mode, nowMs }: WorkBuddyCardProps) {
  const isInitialLoading =
    provider.status === 'error' &&
    provider.refreshing &&
    provider.total_remaining_credits === null;

  const base = provider.base_monthly;
  const bonus = provider.bonus_credits;
  const usage7d = provider.usage_7d;

  const basePct =
    base && base.quota > 0
      ? clamp((base.remaining / base.quota) * 100, 0, 100)
      : base?.remaining_pct ?? null;

  const bonusTotal = bonus ? bonus.remaining + bonus.used : 0;
  const bonusPct =
    bonus && bonusTotal > 0
      ? clamp((bonus.remaining / bonusTotal) * 100, 0, 100)
      : null;

  return (
    <section className="card card-workbuddy" aria-label="WorkBuddy 积分卡片">
      <div className="card-head">
        <div className="provider-identity">
          <div className="provider-icon icon-workbuddy">
            <WorkBuddyIcon />
          </div>
          <div>
            <div className="provider-title-row">
              <h2 className="provider-name">{provider.name}</h2>
              {provider.plan_name && <span className="plan-pill">{provider.plan_name}</span>}
            </div>
            <p className="provider-subtitle tabular-nums">
              {provider.total_remaining_credits !== null
                ? `当前积分 ${formatCredits(provider.total_remaining_credits, 1)} credits`
                : '积分制 · 无固定总上限'}
            </p>
          </div>
        </div>

        <WorkBuddyStatusPill
          status={provider.status}
          refreshing={provider.refreshing || provider.usage_refreshing}
        />
      </div>

      <div className="card-body">
        {isInitialLoading ? (
          <div className="skeleton-stack" aria-label="正在加载积分">
            <div className="skeleton-hero" />
            <div className="skeleton-bar" />
          </div>
        ) : provider.total_remaining_credits === null ? (
          <div className="inline-alert">
            <span className="inline-alert-title">暂时无法获取积分</span>
            <span className="inline-alert-desc">
              {provider.error_message ?? 'CodeBuddy 账单接口暂未返回数据。'}
            </span>
          </div>
        ) : mode === 'quota' ? (
          <div className="meters-stack">
            {base && (
              <div className="meter-block">
                <div className="meter-header">
                  <span className="meter-label">月度基础积分</span>
                  <div className="meter-values">
                    <span className={`meter-number tabular-nums tone-text-${quotaTone(basePct)}`}>
                      {formatCredits(base.remaining, 0)}
                      <span className="meter-denom"> / {formatCredits(base.quota, 0)}</span>
                    </span>
                  </div>
                </div>
                {basePct !== null && (
                  <div
                    className="meter-track"
                    role="progressbar"
                    aria-label="月度基础积分"
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={Math.round(basePct)}
                  >
                    <div
                      className={`meter-fill tone-bg-${quotaTone(basePct)}`}
                      style={{ width: `${basePct}%` }}
                    />
                  </div>
                )}
                <div className="meter-sub">
                  <span className="meter-sub-left">
                    {base.reset_at
                      ? `${formatShortDate(base.reset_at)} 重置`
                      : '按月度周期重置'}
                  </span>
                  <span className="meter-sub-right tabular-nums">
                    已用 {formatCredits(base.used, 1)}
                  </span>
                </div>
              </div>
            )}

            {bonus && (
              <div className="meter-block">
                <div className="meter-header">
                  <span className="meter-label">平台奖励积分</span>
                  <div className="meter-values">
                    <span className={`meter-number tabular-nums tone-text-${quotaTone(bonusPct)}`}>
                      {formatCredits(bonus.remaining, 1)}
                      {bonusTotal > 0 && (
                        <span className="meter-denom"> / {formatCredits(bonusTotal, 0)}</span>
                      )}
                    </span>
                  </div>
                </div>
                {bonusPct !== null && (
                  <div
                    className="meter-track"
                    role="progressbar"
                    aria-label="平台奖励积分余量"
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={Math.round(bonusPct)}
                  >
                    <div
                      className={`meter-fill tone-bg-${quotaTone(bonusPct)}`}
                      style={{ width: `${bonusPct}%` }}
                    />
                  </div>
                )}
                <div className="meter-sub">
                  <span className="meter-sub-left">
                    {bonus.active_grant_count !== null
                      ? `${bonus.active_grant_count} 笔有效`
                      : `累计 ${bonus.grant_count} 笔`}
                    {bonus.nearest_expiry && (
                      <>
                        {' · '}最早{' '}
                        {bonus.nearest_expiry_credits !== null
                          ? `${formatCredits(bonus.nearest_expiry_credits, 1)} 积分`
                          : ''}{' '}
                        于 {formatShortDate(bonus.nearest_expiry)} 到期
                      </>
                    )}
                  </span>
                  <span className="meter-sub-right tabular-nums">
                    已用 {formatCredits(bonus.used, 1)}
                  </span>
                </div>
              </div>
            )}
          </div>
        ) : (
          <div className="meters-stack">
            <QuotaBar
              label="基础额度"
              mode="speed"
              remainingPct={base && base.quota > 0 ? base.remaining_pct : null}
              resetAt={base?.reset_at ?? null}
              windowSeconds={base?.window_seconds ?? null}
              fallbackPacing={base?.pacing}
              nowMs={nowMs}
              rightMetaOverride={
                base?.reset_at ? `${formatShortDate(base.reset_at)} 重置` : '周期未知'
              }
            />

            <WorkBuddyMonthlyBar
              totalRemainingCredits={provider.total_remaining_credits}
              usage7d={usage7d}
              usageRefreshing={provider.usage_refreshing}
            />
          </div>
        )}

        {provider.stale && provider.error_message && provider.total_remaining_credits !== null && (
          <div className="stale-notice">
            <span>缓存快照（{provider.error_message}）</span>
          </div>
        )}
      </div>

      <div className="card-foot">
        {mode === 'speed' && <span className="foot-label">7日均值独立缓存</span>}
        <span className="foot-age tabular-nums">
          {formatRelativeAge(provider.fetched_at, nowMs)}
        </span>
      </div>
    </section>
  );
}

function WorkBuddyMonthlyBar({
  totalRemainingCredits,
  usage7d,
  usageRefreshing,
}: {
  totalRemainingCredits: number;
  usage7d: WorkBuddyUsage7d | null;
  usageRefreshing: boolean;
}) {
  let fillPct = 0;
  let tone = pacingTone({ state: 'unavailable', remaining_time_pct: null, ratio: null, bar_pct: null });
  let verdictBadge = '暂无数据';
  let headlineValue = '—';
  let subLeft = usageRefreshing ? '正在统计近 7 天流水…' : '暂无 7 日消耗数据';
  let isCappedOverflow = false;

  if (usage7d) {
    const days = usage7d.estimated_days_remaining;
    if (days !== null && Number.isFinite(days)) {
      const ratio = days / 30;
      const barPct = clamp(ratio * 100, 0, 100);
      const pacingInfo: PacingInfo = {
        state: 'ready',
        remaining_time_pct: null,
        ratio,
        bar_pct: barPct,
      };
      fillPct = barPct;
      tone = pacingTone(pacingInfo);
      verdictBadge = pacingVerdict(pacingInfo);
      headlineValue = formatPacePct(ratio);
      isCappedOverflow = ratio > 1;
      subLeft = `预计可用 ${formatCredits(days, 1)} 天 · 日均消耗 ${formatCredits(usage7d.daily_avg_credits, 1)}`;
    } else if (totalRemainingCredits > 0) {
      fillPct = 100;
      tone = 'ample';
      verdictBadge = '充裕';
      headlineValue = '∞';
      isCappedOverflow = true;
      subLeft = '近 7 天净消耗为 0 · 30 天内不会用完';
    } else {
      fillPct = 0;
      tone = 'danger';
      verdictBadge = '紧张';
      headlineValue = '0%';
      subLeft = '当前可用积分为 0';
    }
  }

  return (
    <div className="meter-block">
      <div className="meter-header">
        <span className="meter-label">月额度</span>
        <div className="meter-values">
          <span className={`verdict-chip tone-${tone}`}>{verdictBadge}</span>
          <span className={`meter-number tabular-nums tone-text-${tone}`}>
            {headlineValue}
          </span>
        </div>
      </div>

      <div
        className="meter-track"
        role="progressbar"
        aria-label="月额度"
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
        <span className="meter-sub-right tabular-nums">按 30 天基准</span>
      </div>
    </div>
  );
}

function WorkBuddyStatusPill({
  status,
  refreshing,
}: {
  status: 'ok' | 'stale' | 'error';
  refreshing: boolean;
}) {
  if (refreshing) {
    return (
      <span className="status-pill status-refreshing">
        <span className="status-dot pulse" />
        刷新中
      </span>
    );
  }
  if (status === 'ok') {
    return (
      <span className="status-pill status-ok">
        <span className="status-dot" />
        正常
      </span>
    );
  }
  if (status === 'stale') {
    return (
      <span className="status-pill status-stale">
        <span className="status-dot" />
        缓存
      </span>
    );
  }
  return (
    <span className="status-pill status-error">
      <span className="status-dot" />
      异常
    </span>
  );
}
