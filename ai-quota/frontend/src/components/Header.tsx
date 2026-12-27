import type { DisplayMode, ThemePreference } from '../types/quota';
import { formatRelativeAge } from '../lib/pacing';
import { MoonIcon, SunIcon, SystemThemeIcon } from './Icons';

interface HeaderProps {
  mode: DisplayMode;
  onModeChange: (mode: DisplayMode) => void;
  theme: ThemePreference;
  onCycleTheme: () => void;
  lastSyncedAt: string | null;
  refreshing: boolean;
  isMock: boolean;
  nowMs: number;
}

const THEME_LABEL: Record<ThemePreference, string> = {
  system: '跟随系统主题',
  light: '浅色主题',
  dark: '深色主题',
};

export function Header({
  mode,
  onModeChange,
  theme,
  onCycleTheme,
  lastSyncedAt,
  refreshing,
  isMock,
  nowMs,
}: HeaderProps) {
  return (
    <header className="topbar">
      <div className="topbar-left">
        <div className="brand-mark" aria-hidden="true">
          <span className="brand-bar b1" />
          <span className="brand-bar b2" />
          <span className="brand-bar b3" />
        </div>
        <div className="title-group">
          <div className="title-row">
            <h1 className="page-title">AI Harness 额度看板</h1>
            {isMock && <span className="demo-badge">预览数据</span>}
          </div>
          <div className="sync-meta">
            <span className={`sync-dot ${refreshing ? 'is-refreshing' : ''}`} />
            <span>
              {refreshing ? '后台更新缓存中…' : formatRelativeAge(lastSyncedAt, nowMs)}
            </span>
          </div>
        </div>
      </div>

      <div className="topbar-right">
        <div className="mode-switch" role="tablist" aria-label="显示模式切换">
          <span
            className={`mode-switch-thumb pos-${mode === 'quota' ? 0 : mode === 'speed' ? 1 : 2}`}
            aria-hidden="true"
          />
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'quota'}
            className={`mode-btn ${mode === 'quota' ? 'is-active' : ''}`}
            onClick={() => onModeChange('quota')}
          >
            剩余额度
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'speed'}
            className={`mode-btn ${mode === 'speed' ? 'is-active' : ''}`}
            onClick={() => onModeChange('speed')}
          >
            使用速度
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'usage'}
            className={`mode-btn ${mode === 'usage' ? 'is-active' : ''}`}
            onClick={() => onModeChange('usage')}
          >
            使用情况
          </button>
        </div>

        <button
          type="button"
          className="icon-btn"
          onClick={onCycleTheme}
          title={THEME_LABEL[theme]}
          aria-label={THEME_LABEL[theme]}
        >
          {theme === 'light' && <SunIcon width={16} height={16} />}
          {theme === 'dark' && <MoonIcon width={16} height={16} />}
          {theme === 'system' && <SystemThemeIcon width={16} height={16} />}
        </button>
      </div>
    </header>
  );
}
