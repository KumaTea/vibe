import type { DisplayMode, WorkBuddyProvider } from '../types/quota';
import {
  clamp,
  formatCredits,
  formatRelativeAge,
  formatShortDate,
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
            <p className="provider-subtitle">积分制 · 无固定总上限</p>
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
        ) : (
          <>
            <div className="wb-hero">
              <div className="wb-hero-label">当前可用总积分</div>
              <div className="wb-hero-value-row">
                <span className="wb-hero-number tabular-nums">
                  {formatCredits(provider.total_remaining_credits, 1)}
                </span>
                <span className="wb-hero-unit">credits</span>
              </div>
            </div>

            {mode === 'quota' ? (
              <div className="wb-breakdown">
                {base && (
                  <div className="wb-sub-card">
                    <div className="wb-sub-head">
                      <span className="wb-sub-title">月度基础积分</span>
                      <span className="wb-sub-num tabular-nums">
                        <strong>{formatCredits(base.remaining, 0)}</strong>
                        <span className="wb-sub-denom"> / {formatCredits(base.quota, 0)}</span>
                      </span>
                    </div>
                    {basePct !== null && (
                      <div className="meter-track meter-track-thin">
                        <div
                          className="meter-fill tone-bg-steady"
                          style={{ width: `${basePct}%` }}
                        />
                      </div>
                    )}
                    <div className="wb-sub-meta">
                      <span>
                        {base.reset_at
                          ? `${formatShortDate(base.reset_at)} 重置`
                          : '按月度周期重置'}
                      </span>
                      <span className="tabular-nums">
                        已用 {formatCredits(base.used, 1)}
                      </span>
                    </div>
                  </div>
                )}

                {bonus && (
                  <div className="wb-sub-card">
                    <div className="wb-sub-head">
                      <span className="wb-sub-title">
                        平台奖励积分
                        <span className="wb-hint-pill">每日领取 · 按到期先后消耗</span>
                      </span>
                      <span className="wb-sub-num tabular-nums">
                        <strong>{formatCredits(bonus.remaining, 1)}</strong>
                        {bonusTotal > 0 && (
                          <span className="wb-sub-denom"> / {formatCredits(bonusTotal, 0)}</span>
                        )}
                      </span>
                    </div>
                    {bonusPct !== null && (
                      <div
                        className="meter-track meter-track-thin"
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
                    <div className="wb-sub-meta wb-bonus-meta">
                      <span>
                        {bonus.active_grant_count !== null
                          ? `${bonus.active_grant_count} 笔有效`
                          : `累计 ${bonus.grant_count} 笔`}
                        {bonus.nearest_expiry && (
                          <>
                            {' · '}最早{' '}
                            <strong className="tabular-nums">
                              {bonus.nearest_expiry_credits !== null
                                ? `${formatCredits(bonus.nearest_expiry_credits, 1)} 积分`
                                : ''}
                            </strong>{' '}
                            于 <span className="tabular-nums">{formatShortDate(bonus.nearest_expiry)}</span> 到期
                          </>
                        )}
                      </span>
                      <span className="tabular-nums">
                        已用 {formatCredits(bonus.used, 1)}
                      </span>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="wb-speed-stack">
                <div className="wb-kpi-grid">
                  <div className="wb-kpi">
                    <span className="wb-kpi-label">近 7 天日均消耗</span>
                    <span className="wb-kpi-value tabular-nums">
                      {usage7d
                        ? `${formatCredits(usage7d.daily_avg_credits, 2)}`
                        : '—'}
                      {usage7d && <small> /天</small>}
                    </span>
                    <span className="wb-kpi-sub tabular-nums">
                      {usage7d
                        ? `7 日共消耗 ${formatCredits(usage7d.total_credits, 1)}`
                        : provider.usage_refreshing
                          ? '正在统计近 7 天流水…'
                          : '暂无 7 日消耗数据'}
                    </span>
                  </div>

                  <div className="wb-kpi">
                    <span className="wb-kpi-label">预计可用天数</span>
                    <span className="wb-kpi-value tabular-nums">
                      {usage7d ? (
                        usage7d.estimated_days_remaining !== null ? (
                          <>
                            {formatCredits(usage7d.estimated_days_remaining, 1)}
                            <small> 天</small>
                          </>
                        ) : (
                          '暂无消耗'
                        )
                      ) : (
                        '—'
                      )}
                    </span>
                    <span className="wb-kpi-sub">
                      {!usage7d
                        ? provider.usage_refreshing
                          ? '正在统计近 7 天流水…'
                          : '暂无 7 日消耗数据'
                        : usage7d.estimated_days_remaining !== null
                          ? usage7d.stale
                            ? '按 7 日缓存均值估算'
                            : '按当前总积分与 7 日均值估算'
                          : '近 7 天净消耗为 0'}
                    </span>
                  </div>
                </div>

                {base && base.quota > 0 && (
                  <QuotaBar
                    label={`月度基础积分节奏（${formatCredits(base.remaining, 0)}/${formatCredits(base.quota, 0)}）`}
                    mode="speed"
                    remainingPct={base.remaining_pct}
                    resetAt={base.reset_at}
                    windowSeconds={base.window_seconds}
                    fallbackPacing={base.pacing}
                    nowMs={nowMs}
                    rightMetaOverride={
                      base.reset_at ? `${formatShortDate(base.reset_at)} 重置` : '周期未知'
                    }
                  />
                )}
              </div>
            )}
          </>
        )}

        {provider.stale && provider.error_message && provider.total_remaining_credits !== null && (
          <div className="stale-notice">
            <span>缓存快照（{provider.error_message}）</span>
          </div>
        )}
      </div>

      <div className="card-foot">
        <span className="foot-label">
          {mode === 'speed' ? '7日均值独立缓存' : '奖励积分按批次过期'}
        </span>
        <span className="foot-age tabular-nums">
          {formatRelativeAge(provider.fetched_at, nowMs)}
        </span>
      </div>
    </section>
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
