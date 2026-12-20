# ai-quota backend handoff

The backend and [REDACTED] deployment files are implemented. The full contract and unit suite passed on Python 3.11.17 and 3.15.0.

## Changed files

- `backend/main.py`, `backend/config.py`, `backend/cache.py`, and `backend/models.py` implement the HTTP service, validated config, demand-driven cache, and public response models.
- `backend/providers/` contains the Codex stdio, Antigravity CLI and local snapshot, CodeBuddy billing, and Claude config adapters.
- `tests/` checks the JSON Schema extracted from the frozen contract, pacing, static serving and CORS, provider protocols, single-flight refresh and cooldown, backoff, warm restart, and redaction.
- `deploy/ai-quota.service` and `deploy/README.md` provide a systemd user service and setup instructions. Project dependencies and ignored local artifacts are declared in `pyproject.toml` and `.gitignore`.

## Verification

Ran `uv run pytest` twice with a workspace-local uv cache, the PyPI index and offline mode after dependency setup. Both runs exited 0 with **34 passed**. The Python 3.11 run used a separate virtual environment. The standard Windows shell sandbox blocked the shared uv cache and stalled subprocess tests. The verified runs used approved native subprocess access.

The suite uses local subprocess fixtures and mock billing replies for provider checks. Live smoke testing on [REDACTED] was skipped. Systemd startup, production provider login, and tunnel routing are unverified for this build.

## Operating assumptions and open risks

- Run one service process under the account that owns the CLI logins. Relative config paths resolve from its working directory.
- WorkBuddy plan names use an explicit list of public tier labels. An unrecognized upstream label is shown as null. WorkBuddy package listings are undocumented, so a failed or incomplete listing can leave expiry details unavailable and uses the configured base-cycle fallback.
- The disk file uses only the public response schema. A warm restart restores last-good snapshots and freshness deadlines. It applies a conservative cooldown to recorded provider errors. Exact backoff counters are held in memory.
- The frozen default for Gemini is `swr_cli`. Select `manual_local` to follow the operator-managed snapshot workflow discussed in the Phase 0 probe.
