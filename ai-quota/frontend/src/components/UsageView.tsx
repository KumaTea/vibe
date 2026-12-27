import { useMemo, useState } from 'react';
import type {
  ActiveUsageProvider,
  GeminiUnsupportedUsageProvider,
  QuotaResponse,
  UsageResponse,
} from '../types/quota';
import { formatCredits, formatRelativeAge } from '../lib/pacing';
import {
  assignIntensityLevels,
  buildCalendarGrid,
  buildDateRange,
  computeCombinedUsage,
  formatUsageCompact,
  formatUsageExact,
  formatWeekday,
  toDailyMap,
  type CombinedDayPoint,
  type IntensityLevel,
} from '../lib/usage';
import { ChatGPTIcon, GeminiIcon, WorkBuddyIcon } from './Icons';
import { ClaudeCard } from './ClaudeCard';

interface UsageViewProps {
  usage: UsageResponse;
  quota: QuotaResponse | null;
  nowMs: number;
}

interface TooltipState {
  title: string;
  lines: string[];
  x: number;
  y: number;
}

export function UsageView({ usage, quota, nowMs }: UsageViewProps) {
  const [tooltip, setTooltip] = useState<TooltipState | null>(null);

  const showTooltip = (
    event: React.MouseEvent<HTMLElement> | React.FocusEvent<HTMLElement>,
    title: string,
    lines: string[],
  ) => {
    const rect = event.currentTarget.getBoundingClientRect();
    setTooltip({
      title,
      lines,
      x: rect.left + rect.width / 2,
      y: rect.top,
    });
  };

  const hideTooltip = () => setTooltip(null);

  const wbTotal = quota?.providers.workbuddy.total_remaining_credits ?? null;

  return (
    <div className="usage-page">
      <main className="cards-grid">
        <ProviderHeatmapCard
          provider={usage.providers.chatgpt}
          endDate={usage.window.end_date}
          daysCount={usage.window.card_days}
          planName={quota?.providers.chatgpt.subscription.plan_name ?? null}
          subtitle="Codex / ChatGPT 模型池"
          nowMs={nowMs}
          onHoverCell={showTooltip}
          onLeaveCell={hideTooltip}
        />

        {usage.providers.gemini.status === 'unsupported' ? (
          <GeminiUnsupportedCard
            provider={usage.providers.gemini}
            planName={quota?.providers.gemini.subscription.plan_name ?? null}
          />
        ) : (
          <ProviderHeatmapCard
            provider={usage.providers.gemini}
            endDate={usage.window.end_date}
            daysCount={usage.window.card_days}
            planName={quota?.providers.gemini.subscription.plan_name ?? null}
            subtitle="Gemini 自家模型池"
            footNote={`近 ${usage.window.card_days} 天 · 本地同步（tokens）`}
            nowMs={nowMs}
            onHoverCell={showTooltip}
            onLeaveCell={hideTooltip}
          />
        )}

        <ClaudeCard provider={usage.providers.claude} mode="usage" />

        <ProviderHeatmapCard
          provider={usage.providers.workbuddy}
          endDate={usage.window.end_date}
          daysCount={usage.window.card_days}
          planName={quota?.providers.workbuddy.plan_name ?? null}
          subtitle={
            wbTotal !== null
              ? `当前积分 ${formatCredits(wbTotal, 1)} credits`
              : '积分制 · 无固定总上限'
          }
          nowMs={nowMs}
          onHoverCell={showTooltip}
          onLeaveCell={hideTooltip}
        />
      </main>

      <CombinedUsageCard
        usage={usage}
        onHoverCell={showTooltip}
        onLeaveCell={hideTooltip}
      />

      {tooltip && (
        <div
          className="heatmap-tooltip"
          role="tooltip"
          style={{ left: `${tooltip.x}px`, top: `${tooltip.y}px` }}
        >
          <div className="heatmap-tooltip-title tabular-nums">{tooltip.title}</div>
          {tooltip.lines.map((line, i) => (
            <div key={i} className="heatmap-tooltip-line tabular-nums">
              {line}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

interface ProviderHeatmapCardProps {
  provider: ActiveUsageProvider;
  endDate: string;
  daysCount: number;
  planName: string | null;
  subtitle: string;
  footNote?: string;
  nowMs: number;
  onHoverCell: (
    event: React.MouseEvent<HTMLElement> | React.FocusEvent<HTMLElement>,
    title: string,
    lines: string[],
  ) => void;
  onLeaveCell: () => void;
}

function ProviderHeatmapCard({
  provider,
  endDate,
  daysCount,
  planName,
  subtitle,
  footNote,
  nowMs,
  onHoverCell,
  onLeaveCell,
}: ProviderHeatmapCardProps) {
  const isChatGPT = provider.id === 'chatgpt';
  const isGemini = provider.id === 'gemini';
  const isInitialLoading =
    provider.status === 'error' && provider.refreshing && provider.daily.length === 0;

  const { grid, valueMap, levelMap, total30d, activeDays, peak30d } = useMemo(() => {
    const dates = buildDateRange(endDate, daysCount);
    const rawMap = toDailyMap(provider.daily);
    const vals = dates.map((d) => rawMap.get(d) ?? 0);
    const levels = assignIntensityLevels(vals);
    const lMap = new Map<string, IntensityLevel>();
    let sum = 0;
    let active = 0;
    let peak = 0;
    dates.forEach((d, idx) => {
      const v = vals[idx];
      lMap.set(d, levels[idx]);
      sum += v;
      if (v > 0) active += 1;
      if (v > peak) peak = v;
    });
    return {
      grid: buildCalendarGrid(dates),
      valueMap: rawMap,
      levelMap: lMap,
      total30d: sum,
      activeDays: active,
      peak30d: peak,
    };
  }, [endDate, daysCount, provider.daily]);

  const unitLabel = provider.unit === 'tokens' ? 'tokens' : 'credits';

  return (
    <section
      className={`card card-${provider.id}`}
      aria-label={`${provider.name} 近 ${daysCount} 天使用情况`}
    >
      <div className="card-head">
        <div className="provider-identity">
          <div className={`provider-icon icon-${provider.id}`}>
            {isChatGPT ? <ChatGPTIcon /> : isGemini ? <GeminiIcon /> : <WorkBuddyIcon />}
          </div>
          <div>
            <div className="provider-title-row">
              <h2 className="provider-name">{provider.name}</h2>
              {planName && <span className="plan-pill">{planName}</span>}
            </div>
            <p className="provider-subtitle tabular-nums">{subtitle}</p>
          </div>
        </div>

        <UsageStatusPill status={provider.status} refreshing={provider.refreshing} />
      </div>

      <div className="card-body">
        {isInitialLoading ? (
          <div className="skeleton-stack" aria-label="正在加载使用情况">
            <div className="skeleton-bar" />
            <div className="skeleton-bar" />
          </div>
        ) : provider.status === 'error' && provider.daily.length === 0 && !provider.fetched_at ? (
          <div className="inline-alert">
            <span className="inline-alert-title">暂时无法获取使用记录</span>
            <span className="inline-alert-desc">
              {provider.error_message ?? '上游用量接口暂未返回数据，请稍后重试。'}
            </span>
          </div>
        ) : (
          <div className="usage-card-layout">
            <div className="usage-mini-heatmap-wrap">
              <div className="heatmap-body-row">
                <div className="heatmap-weekdays" aria-hidden="true">
                  <span>一</span>
                  <span />
                  <span>三</span>
                  <span />
                  <span>五</span>
                  <span />
                  <span />
                </div>
                <div
                  className="heatmap-grid heatmap-grid-30d"
                  role="grid"
                  aria-label={`${provider.name} 近 ${daysCount} 天每日用量热力图`}
                >
                  {grid.weeks.map((week, colIdx) => (
                    <div key={colIdx} className="heatmap-col" role="row">
                      {week.map((cell, rowIdx) => {
                        if (!cell) {
                          return (
                            <span
                              key={rowIdx}
                              className="heatmap-cell is-pad"
                              aria-hidden="true"
                            />
                          );
                        }
                        const val = valueMap.get(cell.date) ?? 0;
                        const level = levelMap.get(cell.date) ?? 0;
                        const title = `${cell.date} (${formatWeekday(cell.date)})`;
                        const lines = [
                          val > 0
                            ? `${provider.name}：${formatUsageExact(val, provider.unit)}`
                            : '无使用记录 (0)',
                        ];
                        return (
                          <button
                            key={cell.date}
                            type="button"
                            className={`heatmap-cell level-${level}`}
                            aria-label={`${title} ${lines[0]}`}
                            onMouseEnter={(e) => onHoverCell(e, title, lines)}
                            onMouseLeave={onLeaveCell}
                            onFocus={(e) => onHoverCell(e, title, lines)}
                            onBlur={onLeaveCell}
                          />
                        );
                      })}
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="usage-card-metrics">
              <div className="usage-metric">
                <span className="usage-metric-label">近 {daysCount} 天总计</span>
                <span className="usage-metric-val tabular-nums">
                  {formatUsageCompact(total30d, provider.unit)}
                  <small> {unitLabel}</small>
                </span>
              </div>
              <div className="usage-metric">
                <span className="usage-metric-label">活跃天数</span>
                <span className="usage-metric-val tabular-nums">
                  {activeDays}
                  <small> / {daysCount} 天</small>
                </span>
              </div>
              <div className="usage-metric">
                <span className="usage-metric-label">近 {daysCount} 天日峰值</span>
                <span className="usage-metric-val tabular-nums">
                  {formatUsageCompact(peak30d, provider.unit)}
                  <small> {unitLabel}</small>
                </span>
              </div>
            </div>
          </div>
        )}

        {provider.stale && provider.error_message && provider.fetched_at && (
          <div className="stale-notice">
            <span>缓存快照（{provider.error_message}）</span>
          </div>
        )}
      </div>

      <div className="card-foot">
        <span className="foot-label">
          {footNote ?? `近 ${daysCount} 天 · 按日统计（${unitLabel}）`}
        </span>
        <span className="foot-age tabular-nums">
          {formatRelativeAge(provider.fetched_at, nowMs)}
        </span>
      </div>
    </section>
  );
}

function GeminiUnsupportedCard({
  provider,
  planName,
}: {
  provider: GeminiUnsupportedUsageProvider;
  planName: string | null;
}) {
  return (
    <section className="card card-gemini-unsupported" aria-label="Gemini 历史用量不支持卡片">
      <div className="card-head">
        <div className="provider-identity">
          <div className="provider-icon icon-gemini">
            <GeminiIcon />
          </div>
          <div>
            <div className="provider-title-row">
              <h2 className="provider-name">{provider.name}</h2>
              {planName && <span className="plan-pill">{planName}</span>}
            </div>
            <p className="provider-subtitle">Gemini 自家模型池</p>
          </div>
        </div>

        <span className="status-pill status-unsupported">
          <span className="status-dot" />
          暂不支持
        </span>
      </div>

      <div className="card-body card-body-claude">
        <div className="warning-panel" role="note">
          <div className="warning-icon-wrap" aria-hidden="true">
            <svg
              viewBox="0 0 24 24"
              width="20"
              height="20"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.9"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <circle cx="12" cy="12" r="9.25" />
              <path d="M12 8v4.5" />
              <circle cx="12" cy="16.2" r="0.85" fill="currentColor" stroke="none" />
            </svg>
          </div>
          <div className="banned-copy">
            <div className="warning-title">{provider.unsupported_title}</div>
            <p className="banned-desc">{provider.unsupported_description}</p>
          </div>
        </div>

        <div className="banned-specs">
          <div className="spec-item">
            <span className="spec-k">近 30 天用量</span>
            <span className="spec-v">暂不支持</span>
          </div>
          <div className="spec-item">
            <span className="spec-k">汇总统计</span>
            <span className="spec-v">不计入</span>
          </div>
        </div>
      </div>

      <div className="card-foot">
        <span className="foot-label">数据源状态</span>
        <span className="foot-age">暂无接口</span>
      </div>
    </section>
  );
}

type SummaryRange = 30 | 90 | 180 | 365;

const SUMMARY_RANGES: { days: SummaryRange; label: string; title: string }[] = [
  { days: 30, label: '近1月', title: '近 1 月综合使用情况' },
  { days: 90, label: '近3月', title: '近 3 月综合使用情况' },
  { days: 180, label: '近半年', title: '近半年综合使用情况' },
  { days: 365, label: '近1年', title: '近 1 年综合使用情况' },
];

function getDefaultSummaryRange(): SummaryRange {
  if (typeof window !== 'undefined' && window.matchMedia('(max-width: 820px)').matches) {
    return 30;
  }
  return 180;
}

function CombinedUsageCard({
  usage,
  onHoverCell,
  onLeaveCell,
}: {
  usage: UsageResponse;
  onHoverCell: (
    event: React.MouseEvent<HTMLElement> | React.FocusEvent<HTMLElement>,
    title: string,
    lines: string[],
  ) => void;
  onLeaveCell: () => void;
}) {
  const [rangeDays, setRangeDays] = useState<SummaryRange>(getDefaultSummaryRange);
  const endDate = usage.window.end_date;
  const activeRange = SUMMARY_RANGES.find((r) => r.days === rangeDays) ?? SUMMARY_RANGES[2];

  const isWide = rangeDays >= 180;
  const isYearly = rangeDays >= 365;
  const cellPx = isYearly ? 13 : 22;
  const gapPx = isYearly ? 3 : 5;

  const { combined, grid, dayMap, cgTotal, gemTotal, clTotal, wbTotal } = useMemo(() => {
    const result = computeCombinedUsage(
      endDate,
      rangeDays,
      usage.providers.chatgpt.daily,
      usage.providers.gemini.status === 'unsupported' ? [] : usage.providers.gemini.daily,
      usage.providers.claude.daily,
      usage.providers.workbuddy.daily,
    );
    const map = new Map<string, CombinedDayPoint>();
    let cgSum = 0;
    let gemSum = 0;
    let clSum = 0;
    let wbSum = 0;
    for (const item of result.days) {
      map.set(item.date, item);
      cgSum += item.chatgptRaw;
      gemSum += item.geminiRaw;
      clSum += item.claudeRaw;
      wbSum += item.workbuddyRaw;
    }
    return {
      combined: result,
      grid: buildCalendarGrid(
        result.days.map((d) => d.date),
        rangeDays >= 365 ? 3 : 2,
      ),
      dayMap: map,
      cgTotal: cgSum,
      gemTotal: gemSum,
      clTotal: clSum,
      wbTotal: wbSum,
    };
  }, [
    endDate,
    rangeDays,
    usage.providers.chatgpt.daily,
    usage.providers.gemini.status,
    usage.providers.gemini.daily,
    usage.providers.claude.daily,
    usage.providers.workbuddy.daily,
  ]);

  const monthByCol = useMemo(() => {
    const map = new Map<number, string>();
    for (const item of grid.monthLabels) {
      map.set(item.col, item.label);
    }
    return map;
  }, [grid.monthLabels]);

  const geminiActive = usage.providers.gemini.status !== 'unsupported' && gemTotal > 0;
  const claudeActive = clTotal > 0;

  const activeNames: string[] = ['ChatGPT'];
  const activeUnitTags: string[] = ['ChatGPT（tokens）'];
  if (geminiActive) {
    activeNames.push('Gemini');
    activeUnitTags.push('Gemini（tokens）');
  }
  if (claudeActive) {
    activeNames.push('Claude');
    activeUnitTags.push('Claude 历史（tokens）');
  }
  activeNames.push('WorkBuddy');
  activeUnitTags.push('WorkBuddy（credits）');

  const participantsSubtitle = `${activeUnitTags.join('、')}按各自活跃日 P90 标准化后按日叠加`;
  const participantsFoot = `参与统计：${activeNames.join(' · ')}`;
  const useTwoColStats = !isWide && activeNames.length >= 3;

  return (
    <section className="card usage-summary-card" aria-label={activeRange.title}>
      <div className="card-head usage-summary-head">
        <div>
          <div className="provider-title-row">
            <h2 className="provider-name">{activeRange.title}</h2>
            <span className="plan-pill tabular-nums">近 {rangeDays} 天</span>
            <span className="plan-pill tabular-nums">
              活跃 {combined.activeDays} / {combined.totalDays} 天
            </span>
          </div>
          <p className="provider-subtitle">{participantsSubtitle}</p>
        </div>

        <div className="usage-summary-controls">
          <div className="range-switch" role="tablist" aria-label="综合统计时间跨度">
            {SUMMARY_RANGES.map((item) => (
              <button
                key={item.days}
                type="button"
                role="tab"
                aria-selected={rangeDays === item.days}
                className={`range-btn ${rangeDays === item.days ? 'is-active' : ''}`}
                onClick={() => setRangeDays(item.days)}
              >
                {item.label}
              </button>
            ))}
          </div>

          <div className="heatmap-legend" aria-label="活跃度图例">
            <span>少</span>
            <span className="heatmap-cell level-0 is-legend" />
            <span className="heatmap-cell level-1 is-legend" />
            <span className="heatmap-cell level-2 is-legend" />
            <span className="heatmap-cell level-3 is-legend" />
            <span className="heatmap-cell level-4 is-legend" />
            <span>多</span>
          </div>
        </div>
      </div>

      <div className="card-body usage-summary-body">
        <div className={`usage-summary-layout ${isWide ? 'is-stacked' : ''}`}>
          <div className="heatmap-scroll">
            <div className="heatmap-summary-inner">
              <div className="heatmap-month-row" aria-hidden="true">
                <span className="heatmap-weekday-spacer" />
                <div
                  className="heatmap-months-track"
                  style={{
                    gridTemplateColumns: `repeat(${grid.weeks.length}, ${cellPx}px)`,
                    gap: `${gapPx}px`,
                  }}
                >
                  {grid.weeks.map((_, colIdx) => (
                    <span key={colIdx} className="heatmap-month-label">
                      {monthByCol.get(colIdx) ?? ''}
                    </span>
                  ))}
                </div>
              </div>

              <div className="heatmap-body-row">
                <div
                  className={`heatmap-weekdays ${isYearly ? 'heatmap-weekdays-sm' : 'heatmap-weekdays-lg'}`}
                  aria-hidden="true"
                >
                  <span>一</span>
                  <span />
                  <span>三</span>
                  <span />
                  <span>五</span>
                  <span />
                  <span />
                </div>

                <div
                  className="heatmap-grid"
                  style={{
                    gridTemplateColumns: `repeat(${grid.weeks.length}, ${cellPx}px)`,
                    gap: `${gapPx}px`,
                  }}
                  role="grid"
                  aria-label={`近 ${rangeDays} 天综合使用热力图`}
                >
                  {grid.weeks.map((week, colIdx) => (
                    <div
                      key={colIdx}
                      className="heatmap-col"
                      style={{
                        gridTemplateRows: `repeat(7, ${cellPx}px)`,
                        gap: `${gapPx}px`,
                      }}
                      role="row"
                    >
                      {week.map((cell, rowIdx) => {
                        if (!cell) {
                          return (
                            <span
                              key={rowIdx}
                              className={`heatmap-cell ${isYearly ? 'heatmap-cell-sm' : 'heatmap-cell-lg'} is-pad`}
                              aria-hidden="true"
                            />
                          );
                        }
                        const item = dayMap.get(cell.date);
                        const level = item?.level ?? 0;
                        const title = `${cell.date} (${formatWeekday(cell.date)})`;
                        const lines: string[] = [];
                        if (!item || item.combinedScore <= 0) {
                          lines.push('无使用记录');
                        } else {
                          lines.push(`综合指数：${item.combinedScore.toFixed(2)}`);
                          if (item.chatgptRaw > 0) {
                            lines.push(
                              `ChatGPT：${formatUsageExact(item.chatgptRaw, 'tokens')}（${item.chatgptNorm.toFixed(2)}×）`,
                            );
                          }
                          if (item.geminiRaw > 0) {
                            lines.push(
                              `Gemini：${formatUsageExact(item.geminiRaw, 'tokens')}（${item.geminiNorm.toFixed(2)}×）`,
                            );
                          }
                          if (item.claudeRaw > 0) {
                            lines.push(
                              `Claude：${formatUsageExact(item.claudeRaw, 'tokens')}（${item.claudeNorm.toFixed(2)}×）`,
                            );
                          }
                          if (item.workbuddyRaw > 0) {
                            lines.push(
                              `WorkBuddy：${formatUsageExact(item.workbuddyRaw, 'credits')}（${item.workbuddyNorm.toFixed(2)}×）`,
                            );
                          }
                        }
                        return (
                          <button
                            key={cell.date}
                            type="button"
                            className={`heatmap-cell ${isYearly ? 'heatmap-cell-sm' : 'heatmap-cell-lg'} level-${level}`}
                            aria-label={`${title} ${lines.join(' ')}`}
                            onMouseEnter={(e) => onHoverCell(e, title, lines)}
                            onMouseLeave={onLeaveCell}
                            onFocus={(e) => onHoverCell(e, title, lines)}
                            onBlur={onLeaveCell}
                          />
                        );
                      })}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>

          <div
            className={`usage-summary-stats ${isWide ? 'is-strip' : useTwoColStats ? 'is-grid-2' : ''}`}
          >
            <div className="usage-metric">
              <span className="usage-metric-label">ChatGPT {activeRange.label}</span>
              <span className="usage-metric-val tabular-nums">
                {formatUsageCompact(cgTotal, 'tokens')}
                <small> tokens</small>
              </span>
              <span className="usage-metric-sub tabular-nums">
                P90：
                {combined.chatgptP90
                  ? `${formatUsageCompact(combined.chatgptP90, 'tokens')} /天`
                  : '—'}
              </span>
            </div>

            {geminiActive && (
              <div className="usage-metric">
                <span className="usage-metric-label">Gemini {activeRange.label}</span>
                <span className="usage-metric-val tabular-nums">
                  {formatUsageCompact(gemTotal, 'tokens')}
                  <small> tokens</small>
                </span>
                <span className="usage-metric-sub tabular-nums">
                  P90：
                  {combined.geminiP90
                    ? `${formatUsageCompact(combined.geminiP90, 'tokens')} /天`
                    : '—'}
                </span>
              </div>
            )}

            {claudeActive && (
              <div className="usage-metric">
                <span className="usage-metric-label">Claude 历史存档</span>
                <span className="usage-metric-val tabular-nums">
                  {formatUsageCompact(clTotal, 'tokens')}
                  <small> tokens</small>
                </span>
                <span className="usage-metric-sub tabular-nums">
                  P90：
                  {combined.claudeP90
                    ? `${formatUsageCompact(combined.claudeP90, 'tokens')} /天`
                    : '—'}
                </span>
              </div>
            )}

            <div className="usage-metric">
              <span className="usage-metric-label">WorkBuddy {activeRange.label}</span>
              <span className="usage-metric-val tabular-nums">
                {formatUsageCompact(wbTotal, 'credits')}
                <small> credits</small>
              </span>
              <span className="usage-metric-sub tabular-nums">
                P90：
                {combined.workbuddyP90
                  ? `${formatUsageCompact(combined.workbuddyP90, 'credits')} /天`
                  : '—'}
              </span>
            </div>
          </div>
        </div>
      </div>

      <div className="card-foot usage-summary-foot">
        <span className="foot-label">
          标准化口径：各 Harness 按所选周期活跃日 P90 = 1.0，单平台封顶 1.5×
        </span>
        <span className="foot-age">{participantsFoot}</span>
      </div>
    </section>
  );
}

function UsageStatusPill({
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
        统计中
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
