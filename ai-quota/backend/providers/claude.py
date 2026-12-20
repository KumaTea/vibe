from backend.config import ClaudeConfig


def snapshot(config: ClaudeConfig) -> dict:
    return dict(id="claude", name=config.name, status="banned", fetched_at=None, expires_at=None,
                refreshing=False, stale=False, error_message=config.error_title,
                error_title=config.error_title, error_description=config.error_description)
