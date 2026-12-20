# Deploy on Linux (systemd user unit)

Install the checkout at `~/ai-quota` under the account that already owns the Codex, Antigravity and CodeBuddy CLI logins. Use Python 3.11+ and put `uv`, `codex`, and (for CLI mode) `agy` on the unit's PATH. Adjust the unit with a systemd user drop-in if the installation uses different paths.

```sh
cd ~/ai-quota
cp -n config.example.json config.json
chmod 600 config.json
uv sync --no-dev
install -Dm644 deploy/ai-quota.service ~/.config/systemd/user/ai-quota.service
systemctl --user daemon-reload
systemctl --user enable --now ai-quota.service
curl -fsS http://localhost:18765/api/health
```

Enable lingering for this account if the unit must start at boot and stay active after logout. Install the built UI at `frontend/dist/` before starting the unit. Use the configured LAN interface and port 18765 as the existing tunnel's origin. Keep a single service process to enforce the upstream cooldown.

Review the public display labels and CORS origins in `config.json`. To serve Gemini from an operator-updated local file, set `snapshot_source` to `manual_local` and atomically replace `manual_snapshot_path` with raw `agy usage --json` output or a normalized object containing `windows` with `id`, `remaining_pct`, and `reset_at`. Use `disabled` to leave the card inactive.

`/api/health` only checks liveness. A request to `/api/quota` can trigger upstream reads and the first response may show loading. Use `journalctl --user -u ai-quota.service` for provider failure summaries. The provider CLIs manage their existing logins.
