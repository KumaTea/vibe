# Role & Objective
Perform a **read-only security, contract, and logic review** of `ai-quota` (`[REDACTED]`) before deploying it to a public Cloudflare Tunnel endpoint.

# Success Criteria & Done Definition
- Audit all backend code, frontend code, config templates, and deployment files against the checklist below.
- Do NOT edit any files.
- First line of your report MUST be `PASS (no blockers)` if zero `[BLOCKER]` issues exist; otherwise lead with the `[BLOCKER]` list.

<instructions>
Review scope: `backend/`, `frontend/`, `deploy/`, `config.example.json`, `.gitignore`, and `plan/api-contract.md`.
Report ONLY `[BLOCKER]` (security leak, contract violation, broken math, crash/DoS bug) and high-impact `[WARN]` items, citing exact `file:line`:

1. **Public Exposure & Secret/PII Leak Audit**:
   - Can any API endpoint, error handler, HTML/JS bundle, or tracked config leak: emails, account IDs/UIDs, OAuth/Bearer/refresh tokens, raw exception tracebacks, private domains, SSH paths, or internal LAN IPs?
   - Does `/api/quota` enforce `Cache-Control: no-store`, serve cached snapshots immediately via Stale-While-Revalidate (never blocking HTTP threads on expired cache), enforce hard per-provider TTL/cooldown rate limiting + single-flight lock, apply failure backoff, and disallow unauthenticated force-refresh DoS?
   - Is the persisted disk cache (`data/cache.json`) strictly sanitized and gitignored?
2. **Contract & Edge-Case Math Audit**:
   - Do backend responses and frontend rendering match `plan/api-contract.md` field-for-field?
   - Verify **Usage-Speed Mode** formula (`remaining_pct / remaining_time_pct`) in both backend and frontend:
     - `> 100%` MUST clamp bar width to `100%` (zero visual overflow) while preserving accurate display text.
     - Division by zero (`remaining_time == 0`), `remaining_pct == 0`, `remaining_pct == 100`, clock skew, and WorkBuddy `daily_avg_credits == 0` MUST NOT produce `NaN`, `Infinity`, or UI crashes.
3. **Reliability & Isolation**:
   - If one provider fails or times out on `[REDACTED]`, do the remaining 3 cards still render cleanly without blocking or crashing?
   - Are `subprocess` / CLI invocations safe from shell injection, zombie processes, and unbounded memory/file-descriptor leaks?
4. **Open-Source Hygiene**:
   - Confirm personal `config.json` is gitignored and no personal credentials or private domains appear anywhere in the working tree.
</instructions>

<output_contract>
- First line: `PASS (no blockers)` or `FAIL (<N> blockers)`.
- Grouped sections: `[BLOCKER]` (with `file:line`, concrete failure scenario, minimal fix) and `[WARN]`.
- Concise, zero fluff, no edits made.
</output_contract>

<tool_and_persistence_rules>
- Read-only only: allowed to read files and run read-only verification commands (`uv run pytest`, `npm run build`, grep checks).
- Forbidden: editing/writing files, running `git commit`/`git push`.
</tool_and_persistence_rules>
