import type { ClaudeProvider } from '../types/quota';
import { BanShieldIcon, ClaudeIcon } from './Icons';

interface ClaudeCardProps {
  provider: ClaudeProvider;
}

export function ClaudeCard({ provider }: ClaudeCardProps) {
  return (
    <section className="card card-claude" aria-label="Claude 状态卡片">
      <div className="card-head">
        <div className="provider-identity">
          <div className="provider-icon icon-claude">
            <ClaudeIcon />
          </div>
          <div>
            <div className="provider-title-row">
              <h2 className="provider-name">{provider.name}</h2>
              <span className="plan-pill pill-danger">已停用</span>
            </div>
            <p className="provider-subtitle">Anthropic Claude 账号</p>
          </div>
        </div>

        <span className="status-pill status-banned">
          <span className="status-dot" />
          已封号
        </span>
      </div>

      <div className="card-body card-body-claude">
        <div className="banned-panel" role="alert">
          <div className="banned-icon-wrap">
            <BanShieldIcon width={20} height={20} />
          </div>
          <div className="banned-copy">
            <div className="banned-title">{provider.error_title}</div>
            <p className="banned-desc">{provider.error_description}</p>
          </div>
        </div>

        <div className="banned-specs">
          <div className="spec-item">
            <span className="spec-k">5 小时额度</span>
            <span className="spec-v">不可用</span>
          </div>
          <div className="spec-item">
            <span className="spec-k">周额度</span>
            <span className="spec-v">不可用</span>
          </div>
        </div>
      </div>

      <div className="card-foot">
        <span className="foot-label">账号状态</span>
        <span className="foot-age">无法获取</span>
      </div>
    </section>
  );
}
