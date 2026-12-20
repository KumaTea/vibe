import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { DisplayMode, QuotaResponse, ThemePreference } from './types/quota';
import { buildMockQuota } from './lib/mockData';
import { Header } from './components/Header';
import { WindowedCard } from './components/WindowedCard';
import { ClaudeCard } from './components/ClaudeCard';
import { WorkBuddyCard } from './components/WorkBuddyCard';

const SWR_POLL_DELAYS_MS = [2500, 4000, 6000, 8000, 10000];
const THEME_ORDER: ThemePreference[] = ['system', 'light', 'dark'];

function getInitialTheme(): ThemePreference {
  try {
    const saved = localStorage.getItem('ai-quota-theme');
    if (saved === 'light' || saved === 'dark' || saved === 'system') return saved;
  } catch {
    // ignore storage errors
  }
  return 'system';
}

function getMockParam(): 'live-sample' | 'edge' | null {
  const params = new URLSearchParams(window.location.search);
  const mock = params.get('mock');
  if (mock === 'edge') return 'edge';
  if (mock === '1' || mock === 'true') return 'live-sample';
  return null;
}

export function App() {
  const [mode, setMode] = useState<DisplayMode>('quota');
  const [theme, setTheme] = useState<ThemePreference>(getInitialTheme);
  const [data, setData] = useState<QuotaResponse | null>(null);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [isMock, setIsMock] = useState<boolean>(false);
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  const pollTimerRef = useRef<number | null>(null);
  const pollAttemptRef = useRef<number>(0);

  // Sync theme attribute on <html>
  useEffect(() => {
    const root = document.documentElement;
    if (theme === 'system') {
      root.removeAttribute('data-theme');
    } else {
      root.setAttribute('data-theme', theme);
    }
    try {
      localStorage.setItem('ai-quota-theme', theme);
    } catch {
      // ignore
    }
  }, [theme]);

  // Live 15s clock tick for countdowns & live pacing without extra network calls
  useEffect(() => {
    const id = window.setInterval(() => setNowMs(Date.now()), 15000);
    return () => window.clearInterval(id);
  }, []);

  const clearPollTimer = () => {
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  };

  const loadQuota = useCallback(async (isFollowUp = false) => {
    const mockParam = getMockParam();
    if (mockParam) {
      setData(buildMockQuota(mockParam));
      setIsMock(true);
      setFetchError(null);
      setNowMs(Date.now());
      return;
    }

    try {
      const res = await fetch('/api/quota', { cache: 'no-store' });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const payload = (await res.json()) as QuotaResponse;
      setData(payload);
      setIsMock(false);
      setFetchError(null);
      setNowMs(Date.now());

      if (payload.cache.refreshing && pollAttemptRef.current < SWR_POLL_DELAYS_MS.length) {
        const delay = SWR_POLL_DELAYS_MS[pollAttemptRef.current];
        pollAttemptRef.current += 1;
        clearPollTimer();
        pollTimerRef.current = window.setTimeout(() => {
          void loadQuota(true);
        }, delay);
      } else if (!payload.cache.refreshing) {
        pollAttemptRef.current = 0;
      }
    } catch {
      // In local Vite dev mode, if backend isn't running yet, fall back to realistic preview data
      if (import.meta.env.DEV && !isFollowUp) {
        setData(buildMockQuota('live-sample'));
        setIsMock(true);
        setFetchError(null);
        setNowMs(Date.now());
        return;
      }
      setFetchError('无法连接到额度服务，请稍后刷新页面重试。');
    }
  }, []);

  useEffect(() => {
    void loadQuota(false);
    return () => clearPollTimer();
  }, [loadQuota]);

  const cycleTheme = () => {
    setTheme((prev) => THEME_ORDER[(THEME_ORDER.indexOf(prev) + 1) % THEME_ORDER.length]);
  };

  const latestSyncedAt = useMemo(() => {
    if (!data) return null;
    const candidates = [
      data.providers.chatgpt.fetched_at,
      data.providers.gemini.fetched_at,
      data.providers.workbuddy.fetched_at,
    ].filter((v): v is string => Boolean(v));
    if (candidates.length === 0) return data.generated_at;
    return candidates.sort().at(-1) ?? data.generated_at;
  }, [data]);

  return (
    <div className="page-shell">
      <div className="container">
        <Header
          mode={mode}
          onModeChange={setMode}
          theme={theme}
          onCycleTheme={cycleTheme}
          lastSyncedAt={latestSyncedAt}
          refreshing={data?.cache.refreshing ?? false}
          isMock={isMock}
          nowMs={nowMs}
        />

        {mode === 'speed' && (
          <div className="mode-banner" role="note">
            <span className="mode-banner-dot" aria-hidden="true" />
            <span>
              <strong>使用速度模式</strong>：展示「当前剩余额度% ÷ 剩余重置时间%」。超过
              <code className="inline-code">100%</code> 表示按均速在重置前不会用完，进度条自动封顶显示满格不溢出。
            </span>
          </div>
        )}

        {fetchError && !data ? (
          <div className="global-error" role="alert">
            <p>{fetchError}</p>
            <button type="button" className="retry-btn" onClick={() => void loadQuota(false)}>
              重新加载
            </button>
          </div>
        ) : !data ? (
          <main className="cards-grid" aria-busy="true">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="card card-skeleton">
                <div className="skeleton-head" />
                <div className="skeleton-bar" />
                <div className="skeleton-bar" />
              </div>
            ))}
          </main>
        ) : (
          <main className="cards-grid">
            <WindowedCard provider={data.providers.chatgpt} mode={mode} nowMs={nowMs} />
            <WindowedCard provider={data.providers.gemini} mode={mode} nowMs={nowMs} />
            <ClaudeCard provider={data.providers.claude} />
            <WorkBuddyCard provider={data.providers.workbuddy} mode={mode} nowMs={nowMs} />
          </main>
        )}

        <footer className="page-footer">
          <span>按需缓存（SWR）· 无人访问时不主动轮询上游</span>
          {data && (
            <span className="tabular-nums">
              缓存间隔：ChatGPT {Math.round(data.cache.ttls.chatgpt / 60)}m · Gemini{' '}
              {Math.round(data.cache.ttls.gemini / 60)}m · WorkBuddy{' '}
              {Math.round(data.cache.ttls.workbuddy / 60)}m
            </span>
          )}
        </footer>
      </div>
    </div>
  );
}
