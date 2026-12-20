import type { DisplayMode, WindowedProvider } from '../types/quota';
import { daysUntilCalendarDate, formatRelativeAge } from '../lib/pacing';
import { ChatGPTIcon, GeminiIcon } from './Icons';
import { QuotaBar } from './QuotaBar';

interface WindowedCardProps {
  provider: WindowedProvider;
  mode: DisplayMode;
  nowMs: number;
}

export function WindowedCard({ provider, mode, nowMs }: WindowedCardProps) {
  const isChatGPT = provider.id === 'chatgpt';
  const daysToRenewal = daysUntilCalendarDate(provider.subscription.renewal_date, nowMs);
  const hasWindows = provider.windows.length > 0;
  const isInitialLoading = provider.status === 'error' && provider.refreshing && !hasWindows;

  return (
    <section className={`card card-${provider.id}`} aria-label={`${provider.name} 额度卡片`}>
      <div className="card-head">
        <div className="provider-identity">
          <div className={`provider-icon icon-${provider.id}`}>
            {isChatGPT ? <ChatGPTIcon /> : <GeminiIcon />}
          </div>
          <div>
            <div className="provider-title-row">
              <h2 className="provider-name">{provider.name}</h2>
              {provider.subscription.plan_name && (
                <span className="plan-pill">{provider.subscription.plan_name}</span>
              )}
            </div>
            <p className="provider-subtitle">
              {isChatGPT ? 'Codex / ChatGPT 模型池' : 'Gemini 自家模型池'}
            </p>
          </div>
        </div>

        <StatusPill
          status={provider.status}
          refreshing={provider.refreshing}
        />
      </div>

      <div className="card-body">
        {isInitialLoading ? (
          <div className="skeleton-stack" aria-label="正在加载额度">
            <div className="skeleton-bar" />
            <div className="skeleton-bar" />
          </div>
        ) : !hasWindows ? (
          <div className="inline-alert">
            <span className="inline-alert-title">暂时无法获取额度</span>
            <span className="inline-alert-desc">
              {provider.error_message ?? '上游服务暂未返回可用数据，请稍后重试。'}
            </span>
          </div>
        ) : (
          <div className="meters-stack">
            {provider.windows.map((win) => (
              <QuotaBar
                key={win.id}
                label={win.label}
                mode={mode}
                remainingPct={win.remaining_pct}
                resetAt={win.reset_at}
                windowSeconds={win.window_seconds}
                fallbackPacing={win.pacing}
                nowMs={nowMs}
              />
            ))}
          </div>
        )}

        {provider.stale && provider.error_message && hasWindows && (
          <div className="stale-notice">
            <span>缓存快照（{provider.error_message}）</span>
          </div>
        )}
      </div>

      <div className="card-foot">
        <div className="renewal-meta">
          <span className="foot-label">订阅续费</span>
          {provider.subscription.renewal_date ? (
            <span className="foot-value tabular-nums">
              {provider.subscription.renewal_date}
              {daysToRenewal !== null && daysToRenewal >= 0 && (
                <span className="days-tag">
                  {daysToRenewal === 0 ? '今日续费' : `${daysToRenewal}天后`}
                </span>
              )}
            </span>
          ) : (
            <span className="foot-muted">未配置</span>
          )}
        </div>
        <span className="foot-age tabular-nums">
          {formatRelativeAge(provider.fetched_at, nowMs)}
        </span>
      </div>
    </section>
  );
}

function StatusPill({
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
