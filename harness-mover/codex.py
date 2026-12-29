"""Codex (Desktop + CLI) project & session migration adapter.

Handles Codex's dual-ID architecture:
- Electron state: `.codex-global-state.sqlite` (legacy UUIDs, thread-project-assignments, sidebar ordering)
- App-Server DB:  `state_*.sqlite` (UUIDv7 projects, project_roots, threads.cwd with `\\\\?\\`, sandbox_policy)
- Local catalog:  `sqlite/codex.db` (+ `codex-dev.db` if present)
- Rollout files:  `sessions/YYYY/MM/DD/rollout-*.jsonl` and `.jsonl.zst` (via stdlib `compression.zstd`)
- Trust config:   `config.toml` (`[projects.'...']`)
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from _common import (
    BackupManager,
    MigrationPlan,
    MigrationResult,
    ProjectInfo,
    SessionInfo,
    checkpoint_and_close,
    norm_path,
    open_sqlite_ro,
    path_variants,
    strip_win_prefix,
    to_win_extended_path,
    to_win_path,
)

DEFAULT_DATA_DIR = Path.home() / ".codex"

try:
    from compression import zstd as _stdlib_zstd  # Python 3.14+
except ImportError:
    _stdlib_zstd = None

try:
    import zstandard as _third_zstd  # optional fallback for Python <3.14
except ImportError:
    _third_zstd = None


def _zstd_decompress(data: bytes) -> bytes | None:
    if _stdlib_zstd is not None:
        return _stdlib_zstd.decompress(data)
    if _third_zstd is not None:
        return _third_zstd.ZstdDecompressor().decompress(data)
    return None


def _zstd_compress(data: bytes) -> bytes | None:
    if _stdlib_zstd is not None:
        return _stdlib_zstd.compress(data)
    if _third_zstd is not None:
        return _third_zstd.ZstdCompressor().compress(data)
    return None


def _find_state_db(data_dir: Path) -> Path | None:
    dbs = sorted(
        (p for p in data_dir.glob("state_*.sqlite") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return dbs[0] if dbs else None


def _read_global_settings(conn: sqlite3.Connection) -> tuple[dict[str, Any], str | None, dict[str, Any]]:
    """Return (global_dict, owner_scope_name, owner_dict)."""
    g: dict[str, Any] = {}
    for k, v in conn.execute("SELECT key, value FROM settings WHERE scope='global'"):
        try:
            g[k] = json.loads(v)
        except ValueError:
            g[k] = v

    owner_scope = None
    owner_id = g.get("electron-renderer-content-owner")
    if isinstance(owner_id, str) and owner_id:
        owner_scope = f"electron-owner-atoms:{owner_id}"
    else:
        row = conn.execute(
            "SELECT DISTINCT scope FROM settings WHERE scope LIKE 'electron-owner-atoms:%' LIMIT 1"
        ).fetchone()
        if row:
            owner_scope = row[0]

    owner: dict[str, Any] = {}
    if owner_scope:
        for k, v in conn.execute("SELECT key, value FROM settings WHERE scope=?", (owner_scope,)):
            try:
                owner[k] = json.loads(v)
            except ValueError:
                owner[k] = v
    return g, owner_scope, owner


def _find_local_host_key(id_map_by_host: dict[str, Any]) -> str:
    for k in id_map_by_host:
        if k.lower().startswith("local:"):
            return k
    return f"local:{to_win_path(DEFAULT_DATA_DIR)}"


def _is_subagent_source(source: str) -> bool:
    s = (source or "").strip()
    return s.startswith("{") and '"subagent"' in s


def _extract_parent_from_sandbox(sandbox_policy: str, known_ids: set[str]) -> str:
    """Guardian subagent sandbox_policy embeds parent thread's visualizations/<date>/<parent_id> path."""
    if not sandbox_policy:
        return ""
    for m in re.finditer(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", sandbox_policy, re.I):
        cid = m.group(0).lower()
        if cid in known_ids:
            return cid
    return ""


def _rewrite_path_str(val: str, src_norms: set[str], dst_win: str) -> tuple[str, bool]:
    """Replace path if it equals or is nested under any src_norm, preserving slash style & `\\\\?\\`."""
    if not isinstance(val, str) or not val:
        return val, False
    has_ext = val.startswith("\\\\?\\")
    raw = strip_win_prefix(val)
    use_slash = "/" in raw and "\\" not in raw
    norm = norm_path(raw)
    if not norm:
        return val, False

    for sn in src_norms:
        if norm == sn:
            out = dst_win.replace("\\", "/") if use_slash else dst_win
            if has_ext:
                out = to_win_extended_path(dst_win)
            return out, (out != val)
        prefix = sn if sn.endswith("\\") else sn + "\\"
        if norm.startswith(prefix):
            # Preserve exact suffix casing from raw string
            raw_bs = raw.replace("/", "\\")
            suffix = raw_bs[len(prefix):]
            combined = dst_win.rstrip("\\") + "\\" + suffix
            out = combined.replace("\\", "/") if use_slash else combined
            if has_ext:
                out = to_win_extended_path(combined)
            return out, (out != val)
    return val, False


def _rewrite_json_paths(obj: Any, src_norms: set[str], dst_win: str) -> tuple[Any, bool]:
    changed = False
    if isinstance(obj, str):
        return _rewrite_path_str(obj, src_norms, dst_win)
    if isinstance(obj, list):
        out_l = []
        for item in obj:
            ni, ch = _rewrite_json_paths(item, src_norms, dst_win)
            changed = changed or ch
            out_l.append(ni)
        return out_l, changed
    if isinstance(obj, dict):
        out_d = {}
        for k, v in obj.items():
            nv, ch = _rewrite_json_paths(v, src_norms, dst_win)
            changed = changed or ch
            out_d[k] = nv
        return out_d, changed
    return obj, False


def _locate_rollout_file(data_dir: Path, rollout_path_str: str) -> Path | None:
    if not rollout_path_str:
        return None
    p = Path(strip_win_prefix(rollout_path_str))
    candidates = [
        p,
        Path(str(p) + ".zst"),
        data_dir / "archived_sessions" / p.name,
        data_dir / "archived_sessions" / (p.name + ".zst"),
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def _patch_rollout_file(path: Path, src_norms: set[str], dst_win: str) -> tuple[bool, str]:
    """Patch cwd & runtime_workspace_roots in session_meta/turn_context lines of .jsonl or .jsonl.zst."""
    is_zst = path.suffix.lower() == ".zst"
    raw_bytes = path.read_bytes()
    if is_zst:
        text_bytes = _zstd_decompress(raw_bytes)
        if text_bytes is None:
            return False, f"跳过压缩 rollout（缺少 zstd 支持）：{path.name}"
    else:
        text_bytes = raw_bytes

    lines = text_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
    changed = False
    out_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            out_lines.append(line)
            continue
        try:
            obj = json.loads(stripped)
        except ValueError:
            out_lines.append(line)
            continue
        rec_type = obj.get("type")
        payload = obj.get("payload")
        if rec_type in ("session_meta", "turn_context") and isinstance(payload, dict):
            line_changed = False
            if isinstance(payload.get("cwd"), str):
                new_cwd, ch = _rewrite_path_str(payload["cwd"], src_norms, dst_win)
                if ch:
                    payload["cwd"] = new_cwd
                    line_changed = True
            if isinstance(payload.get("runtime_workspace_roots"), list):
                new_roots, ch = _rewrite_json_paths(payload["runtime_workspace_roots"], src_norms, dst_win)
                if ch:
                    payload["runtime_workspace_roots"] = new_roots
                    line_changed = True
            if line_changed:
                changed = True
                ending = "\n" if line.endswith("\n") else ""
                out_lines.append(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + ending)
                continue
        out_lines.append(line)

    if not changed:
        return False, ""

    new_text_bytes = "".join(out_lines).encode("utf-8")
    if is_zst:
        new_raw = _zstd_compress(new_text_bytes)
        if new_raw is None:
            return False, f"跳过压缩 rollout（缺少 zstd 编码器）：{path.name}"
    else:
        new_raw = new_text_bytes

    st = path.stat()
    tmp = path.with_name(path.name + ".hm_tmp")
    tmp.write_bytes(new_raw)
    tmp.replace(path)
    os.utime(path, (st.st_atime, st.st_mtime))
    return True, ""


def _ensure_config_toml_trusted(config_path: Path, dst_win: str) -> bool:
    """Ensure `[projects.'<dst_win>']` trust_level = 'trusted' exists in config.toml."""
    if not config_path.is_file():
        return False
    text = config_path.read_text(encoding="utf-8", errors="replace")
    dst_norm = norm_path(dst_win)
    pat = re.compile(r"""^\s*\[projects\.(['"])(.+?)\1\]\s*$""", re.M)
    for m in pat.finditer(text):
        quote_ch, raw_p = m.group(1), m.group(2)
        if quote_ch == '"':
            raw_p = raw_p.replace("\\\\", "\\")
        if norm_path(raw_p) == dst_norm:
            return False  # already present

    nl = "\r\n" if "\r\n" in text else "\n"
    sep = "" if text.endswith(("\n", "\r")) else nl
    addition = f"{sep}{nl}[projects.'{dst_win}']{nl}trust_level = \"trusted\"{nl}"
    tmp = config_path.with_name(config_path.name + ".hm_tmp")
    tmp.write_text(text + addition, encoding="utf-8")
    tmp.replace(config_path)
    return True


# ---------------------------------------------------------------- Public Adapter API

def is_available(data_dir: Path = DEFAULT_DATA_DIR) -> bool:
    return (
        data_dir.is_dir()
        and (data_dir / ".codex-global-state.sqlite").is_file()
        and _find_state_db(data_dir) is not None
    )


def list_projects(data_dir: Path = DEFAULT_DATA_DIR) -> list[ProjectInfo]:
    if not is_available(data_dir):
        return []
    state_db = _find_state_db(data_dir)
    assert state_db is not None
    gs_db = data_dir / ".codex-global-state.sqlite"

    g_conn = open_sqlite_ro(gs_db)
    try:
        g, _, _ = _read_global_settings(g_conn)
    finally:
        g_conn.close()

    local_projects: dict[str, dict[str, Any]] = g.get("local-projects") or {}
    id_map_by_host: dict[str, dict[str, str]] = g.get("app-server-project-id-by-legacy-project-id-by-host") or {}
    host_key = _find_local_host_key(id_map_by_host)
    legacy_to_as: dict[str, str] = id_map_by_host.get(host_key) or {}
    as_to_legacy: dict[str, str] = {v: k for k, v in legacy_to_as.items()}
    tpa: dict[str, dict[str, Any]] = g.get("thread-project-assignments") or {}

    s_conn = open_sqlite_ro(state_db)
    try:
        as_projects: dict[str, dict[str, Any]] = {}
        for pid, name, meta, pos in s_conn.execute(
            "SELECT id, name, metadata, position FROM projects ORDER BY position"
        ):
            roots = [
                r[0]
                for r in s_conn.execute(
                    "SELECT path FROM project_roots WHERE project_id=? ORDER BY position", (pid,)
                )
            ]
            as_projects[pid] = {"id": pid, "name": name, "metadata": meta, "position": pos, "roots": roots}

        # Count active non-subagent threads per norm_path
        cwd_counts: dict[str, int] = {}
        for cwd, src in s_conn.execute("SELECT cwd, source FROM threads"):
            if _is_subagent_source(src):
                continue
            nk = norm_path(cwd)
            if nk:
                cwd_counts[nk] = cwd_counts.get(nk, 0) + 1
    finally:
        s_conn.close()

    results: list[ProjectInfo] = []
    seen_as: set[str] = set()

    for lid, lp in local_projects.items():
        if not isinstance(lp, dict):
            continue
        as_id = legacy_to_as.get(lid, "")
        if as_id:
            seen_as.add(as_id)
        roots = list(lp.get("rootPaths") or [])
        if as_id and as_id in as_projects and not roots:
            roots = list(as_projects[as_id]["roots"])
        assigned_cnt = sum(1 for v in tpa.values() if isinstance(v, dict) and v.get("projectId") == lid)
        cwd_cnt = sum(cwd_counts.get(norm_path(r), 0) for r in roots)
        has_backing = bool(lp.get("chatGptBacking")) or (
            as_id in as_projects and "chatGptBacking" in str(as_projects[as_id].get("metadata") or "")
        )
        results.append(
            ProjectInfo(
                harness="codex",
                id=lid,
                name=str(lp.get("name") or (as_projects[as_id]["name"] if as_id in as_projects else lid)),
                paths=[to_win_path(r) for r in roots if r],
                session_count=max(assigned_cnt, cwd_cnt),
                extra={
                    "legacy_id": lid,
                    "app_server_id": as_id,
                    "has_chatgpt_backing": has_backing,
                    "raw_local_project": lp,
                },
            )
        )

    for as_id, ap in as_projects.items():
        if as_id in seen_as:
            continue
        lid = as_to_legacy.get(as_id, "")
        roots = [to_win_path(r) for r in ap["roots"] if r]
        cwd_cnt = sum(cwd_counts.get(norm_path(r), 0) for r in roots)
        results.append(
            ProjectInfo(
                harness="codex",
                id=lid or as_id,
                name=ap["name"],
                paths=roots,
                session_count=cwd_cnt,
                extra={
                    "legacy_id": lid,
                    "app_server_id": as_id,
                    "has_chatgpt_backing": "chatGptBacking" in str(ap.get("metadata") or ""),
                },
            )
        )
    return results


def find_project_by_path(path_str: str, data_dir: Path = DEFAULT_DATA_DIR) -> ProjectInfo | None:
    targets = path_variants(path_str)
    for p in list_projects(data_dir):
        for r in p.paths:
            if norm_path(r) in targets:
                return p
    return None


def list_sessions(
    project: ProjectInfo | None = None,
    workspace_path: str | None = None,
    data_dir: Path = DEFAULT_DATA_DIR,
) -> tuple[list[SessionInfo], list[SessionInfo]]:
    """Return (user_sessions, subagent_sessions) belonging to project/workspace, sorted by created_at."""
    if not is_available(data_dir):
        return [], []
    state_db = _find_state_db(data_dir)
    assert state_db is not None
    gs_db = data_dir / ".codex-global-state.sqlite"

    g_conn = open_sqlite_ro(gs_db)
    try:
        g, _, _ = _read_global_settings(g_conn)
    finally:
        g_conn.close()
    tpa: dict[str, dict[str, Any]] = g.get("thread-project-assignments") or {}

    target_norms: set[str] = set()
    if project:
        for r in project.paths:
            target_norms.update(path_variants(r))
    if workspace_path:
        target_norms.update(path_variants(workspace_path))

    src_legacy_id = (project.extra.get("legacy_id") or "") if project else ""
    src_as_id = (project.extra.get("app_server_id") or "") if project else ""

    assigned_ids = {
        tid for tid, v in tpa.items()
        if src_legacy_id and isinstance(v, dict) and v.get("projectId") == src_legacy_id
    }

    s_conn = open_sqlite_ro(state_db)
    try:
        spawn_parent: dict[str, str] = {}
        for parent_id, child_id in s_conn.execute("SELECT parent_thread_id, child_thread_id FROM thread_spawn_edges"):
            spawn_parent[child_id] = parent_id

        rows = s_conn.execute(
            """
            SELECT id, rollout_path, created_at, updated_at, source, cwd, title, name,
                   sandbox_policy, project_id, archived
            FROM threads
            """
        ).fetchall()
    finally:
        s_conn.close()

    matched_rows = []
    for row in rows:
        tid, rp, cat, uat, source, cwd, title, name, sp, pid, archived = row
        in_scope = (
            tid in assigned_ids
            or (src_as_id and pid == src_as_id)
            or (target_norms and norm_path(cwd) in target_norms)
        )
        if in_scope:
            matched_rows.append(row)

    user_sessions: list[SessionInfo] = []
    sub_sessions: list[SessionInfo] = []
    user_id_set: set[str] = set()

    for row in matched_rows:
        tid, rp, cat, uat, source, cwd, title, name, sp, pid, archived = row
        is_sub = _is_subagent_source(source)
        disp_title = (name or title or "").strip()
        sinfo = SessionInfo(
            harness="codex",
            id=tid,
            title=disp_title,
            created_at=float(cat) if cat else None,
            updated_at=float(uat) if uat else None,
            project_id=src_legacy_id or (pid or ""),
            cwd=strip_win_prefix(cwd or ""),
            is_subagent=is_sub,
            parent_id=spawn_parent.get(tid, ""),
            extra={"rollout_path": rp, "sandbox_policy": sp or "", "archived": bool(archived)},
        )
        if is_sub:
            sub_sessions.append(sinfo)
        else:
            user_sessions.append(sinfo)
            user_id_set.add(tid.lower())

    # Link subagents to their parent user thread via spawn_edges or sandbox_policy visualizations path
    user_by_lower = {u.id.lower(): u for u in user_sessions}
    for sub in sub_sessions:
        pid = sub.parent_id.lower() if sub.parent_id else ""
        if not pid or pid not in user_by_lower:
            pid = _extract_parent_from_sandbox(sub.extra.get("sandbox_policy", ""), user_id_set)
            if pid:
                sub.parent_id = user_by_lower[pid].id
        if pid and pid in user_by_lower:
            user_by_lower[pid].subagent_ids.append(sub.id)

    user_sessions.sort(key=lambda s: (s.created_at or 0.0, s.id))
    sub_sessions.sort(key=lambda s: (s.created_at or 0.0, s.id))
    return user_sessions, sub_sessions


def build_plan(
    src_path: str,
    dst_path: str,
    *,
    mode: str = "merge",
    selected_ids: set[str] | None = None,
    create_target: bool = False,
    target_name: str | None = None,
    data_dir: Path = DEFAULT_DATA_DIR,
) -> MigrationPlan:
    dst_win = to_win_path(dst_path)
    resolved_target_name = (target_name or "").strip() or Path(dst_win).name
    src_proj = find_project_by_path(src_path, data_dir)
    dst_proj = find_project_by_path(dst_path, data_dir)

    plan = MigrationPlan(
        harness="codex",
        mode=mode,
        src_project=src_proj,
        dst_project=dst_proj,
        target_cwd=dst_win,
        create_target=create_target,
        target_name=resolved_target_name,
    )

    if not is_available(data_dir):
        plan.warnings.append("未检测到 Codex 本地数据目录或数据库。")
        return plan

    if src_proj is None:
        # Still check if orphan threads exist for src_path
        u_all, sub_all = list_sessions(None, src_path, data_dir)
        if not u_all and not sub_all:
            return plan
    else:
        u_all, sub_all = list_sessions(src_proj, src_path, data_dir)

    if src_proj and src_proj.extra.get("has_chatgpt_backing") and mode == "merge":
        plan.warnings.append(
            f"源项目 '{src_proj.name}' 带有 ChatGPT 云端项目绑定 (chatGptBacking)，"
            "合并后本地记录将移入目标项目，但云端 ChatGPT 项目本身不会被自动合并。"
        )

    if dst_proj is None and not create_target:
        plan.needs_target_creation = True
        plan.sessions = u_all if mode == "merge" else [s for s in u_all if selected_ids and s.id in selected_ids]
        plan.subagent_sessions = sub_all if mode == "merge" else [
            sub for sub in sub_all if sub.parent_id in {s.id for s in plan.sessions}
        ]
        plan.warnings.append(
            f"目标项目 {dst_win} 在 Codex 中尚未注册（默认可新建为 '{resolved_target_name}'，或加 --create-target 自动注册）。"
        )
        return plan

    if dst_proj and src_proj and dst_proj.id == src_proj.id:
        plan.warnings.append("源项目与目标项目相同，跳过。")
        return plan

    if mode == "pick":
        if selected_ids is None:
            selected_ids = set()
        picked = [s for s in u_all if s.id in selected_ids]
        picked_ids = {s.id for s in picked}
        # Include any subagent linked to a picked parent
        picked_subs = [sub for sub in sub_all if sub.parent_id in picked_ids]
        plan.sessions = picked
        plan.subagent_sessions = picked_subs
    else:
        plan.sessions = u_all
        plan.subagent_sessions = sub_all

    if not plan.has_work:
        return plan

    # Collect files to backup
    state_db = _find_state_db(data_dir)
    assert state_db is not None
    files: list[Path] = [
        state_db,
        data_dir / ".codex-global-state.sqlite",
        data_dir / "config.toml",
    ]
    for cat_name in ("codex.db", "codex-dev.db"):
        cp = data_dir / "sqlite" / cat_name
        if cp.is_file():
            files.append(cp)

    rollout_files: list[Path] = []
    for s in plan.sessions + plan.subagent_sessions:
        rf = _locate_rollout_file(data_dir, s.extra.get("rollout_path", ""))
        if rf:
            rollout_files.append(rf)
            files.append(rf)

    plan.files_to_backup = files
    plan.extra["rollout_files"] = rollout_files
    plan.extra["src_norms"] = path_variants(src_path) | (
        {norm_path(r) for r in src_proj.paths} if src_proj else set()
    )

    if dst_proj is None and create_target:
        plan.actions.append(f"新建 Codex 目标项目 '{resolved_target_name}' ({dst_win})")
    plan.actions.append(
        f"迁移 {len(plan.sessions)} 条主线程 + {len(plan.subagent_sessions)} 条子/guardian线程 → {dst_win}"
    )
    plan.actions.append(
        f"更新 state_5.sqlite (cwd + sandbox_policy)、.codex-global-state.sqlite (thread-project-assignments)、"
        f"sqlite/codex.db (local_thread_catalog)、{len(rollout_files)} 个 rollout 文件、config.toml 信任项"
    )
    if mode == "merge" and src_proj:
        plan.actions.append(f"清理源项目 '{src_proj.name}' ({src_proj.id}) 在双轨注册表及侧边栏排序中的记录")
    return plan


def apply_plan(
    plan: MigrationPlan,
    backup: BackupManager,
    data_dir: Path = DEFAULT_DATA_DIR,
) -> MigrationResult:
    if not plan.has_work:
        return MigrationResult(harness="codex", ok=True, details=["无需修改"])
    if plan.dst_project is None and not plan.create_target:
        return MigrationResult(harness="codex", ok=False, error="目标项目不存在且未启用 --create-target")

    for f in plan.files_to_backup:
        backup.backup_file(f)

    state_db = _find_state_db(data_dir)
    assert state_db is not None
    gs_db = data_dir / ".codex-global-state.sqlite"
    dst_win = plan.target_cwd
    dst_ext = to_win_extended_path(dst_win)
    src_norms: set[str] = plan.extra.get("src_norms") or set()
    now_ms = int(time.time() * 1000)

    all_threads = plan.sessions + plan.subagent_sessions
    all_tids = {t.id for t in all_threads}
    user_tids = {t.id for t in plan.sessions}

    # Resolve or create target IDs
    dst_legacy_id = ""
    dst_as_id = ""
    creating_new = plan.dst_project is None
    if plan.dst_project:
        dst_legacy_id = plan.dst_project.extra.get("legacy_id") or ""
        dst_as_id = plan.dst_project.extra.get("app_server_id") or ""
    if not dst_legacy_id:
        dst_legacy_id = str(uuid.uuid4())
    if not dst_as_id:
        dst_as_id = str(uuid.uuid4())

    src_legacy_id = (plan.src_project.extra.get("legacy_id") or "") if plan.src_project else ""
    src_as_id = (plan.src_project.extra.get("app_server_id") or "") if plan.src_project else ""

    details: list[str] = []
    warnings: list[str] = []

    dst_name = (plan.target_name or "").strip() or Path(dst_win).name
    # 1. Update state_5.sqlite
    s_conn = sqlite3.connect(str(state_db), timeout=10.0)
    try:
        s_conn.execute("PRAGMA foreign_keys = ON")
        if creating_new:
            max_pos = s_conn.execute("SELECT COALESCE(MAX(position), -1) FROM projects").fetchone()[0]
            s_conn.execute(
                "INSERT OR IGNORE INTO projects (id, name, metadata, position, created_at_ms, updated_at_ms) "
                "VALUES (?, ?, '{}', ?, ?, ?)",
                (dst_as_id, dst_name, max_pos + 1, now_ms, now_ms),
            )
            s_conn.execute(
                "INSERT OR IGNORE INTO project_roots (project_id, position, path) VALUES (?, 0, ?)",
                (dst_as_id, dst_win),
            )
            s_conn.execute(
                "INSERT OR IGNORE INTO project_idempotency_keys (key, project_id, created_at_ms) VALUES (?, ?, ?)",
                (dst_legacy_id, dst_as_id, now_ms),
            )

        updated_threads = 0
        for tid in all_tids:
            row = s_conn.execute(
                "SELECT cwd, sandbox_policy, project_id FROM threads WHERE id=?", (tid,)
            ).fetchone()
            if not row:
                continue
            old_cwd, old_sp, old_pid = row
            new_cwd = dst_ext if (old_cwd or "").startswith("\\\\?\\") else dst_win
            new_sp = old_sp
            if old_sp:
                try:
                    sp_obj = json.loads(old_sp)
                    sp_obj2, sp_ch = _rewrite_json_paths(sp_obj, src_norms, dst_win)
                    if sp_ch:
                        new_sp = json.dumps(sp_obj2, ensure_ascii=False, separators=(",", ":"))
                except ValueError:
                    pass
            new_pid = dst_as_id if old_pid is not None else None
            s_conn.execute(
                "UPDATE threads SET cwd=?, sandbox_policy=?, project_id=? WHERE id=?",
                (new_cwd, new_sp, new_pid, tid),
            )
            updated_threads += 1

        if plan.mode == "merge" and src_as_id:
            s_conn.execute("DELETE FROM project_idempotency_keys WHERE project_id=?", (src_as_id,))
            s_conn.execute("DELETE FROM projects WHERE id=?", (src_as_id,))
            details.append(f"state_5.sqlite: 更新 {updated_threads} 条线程，删除源项目 {src_as_id}")
        else:
            details.append(f"state_5.sqlite: 更新 {updated_threads} 条线程")
    finally:
        checkpoint_and_close(s_conn)

    # 2. Update .codex-global-state.sqlite
    g_conn = sqlite3.connect(str(gs_db), timeout=10.0)
    try:
        g, owner_scope, owner = _read_global_settings(g_conn)

        def _set_setting(scope: str, key: str, val: Any) -> None:
            g_conn.execute(
                "INSERT INTO settings (scope, key, value) VALUES (?, ?, ?) "
                "ON CONFLICT(scope, key) DO UPDATE SET value=excluded.value",
                (scope, key, json.dumps(val, ensure_ascii=False, separators=(",", ":"))),
            )

        # local-projects & host map
        local_projects: dict[str, Any] = dict(g.get("local-projects") or {})
        id_map_by_host: dict[str, dict[str, str]] = dict(
            g.get("app-server-project-id-by-legacy-project-id-by-host") or {}
        )
        host_key = _find_local_host_key(id_map_by_host)
        host_map = dict(id_map_by_host.get(host_key) or {})

        if creating_new or dst_legacy_id not in local_projects:
            local_projects[dst_legacy_id] = {
                "id": dst_legacy_id,
                "name": dst_name,
                "rootPaths": [dst_win],
                "createdAt": now_ms,
                "updatedAt": now_ms,
            }
            host_map[dst_legacy_id] = dst_as_id

        # thread-project-assignments & membership host ids
        tpa: dict[str, Any] = dict(g.get("thread-project-assignments") or {})
        tmh: dict[str, Any] = dict(g.get("thread-project-membership-host-ids") or {})
        for tid in user_tids:
            tpa[tid] = {"projectKind": "local", "projectId": dst_legacy_id}
            tmh[tid] = "local"
        _set_setting("global", "thread-project-assignments", tpa)
        _set_setting("global", "thread-project-membership-host-ids", tmh)

        # project-order
        proj_order = list(g.get("project-order") or [])
        if dst_legacy_id not in proj_order:
            proj_order.insert(0, dst_legacy_id)

        if plan.mode == "merge" and src_legacy_id:
            local_projects.pop(src_legacy_id, None)
            host_map.pop(src_legacy_id, None)
            proj_order = [x for x in proj_order if x != src_legacy_id]

            # Update owner-scoped sidebar keys
            if owner_scope:
                src_token = f"codex:project:{src_legacy_id}"
                dst_token = f"codex:project:{dst_legacy_id}"

                uspo = owner.get("unified-sidebar-project-order-v1")
                if isinstance(uspo, list):
                    uspo2 = [x for x in uspo if x != src_token]
                    if creating_new and dst_token not in uspo2:
                        uspo2.insert(0, dst_token)
                    _set_setting(owner_scope, "unified-sidebar-project-order-v1", uspo2)

                scs = owner.get("sidebar-custom-sections-v3")
                if isinstance(scs, dict):
                    scs_changed = False
                    for acc_val in scs.values():
                        if isinstance(acc_val, dict) and isinstance(acc_val.get("sections"), list):
                            for sec in acc_val["sections"]:
                                if isinstance(sec, dict) and isinstance(sec.get("itemKeys"), list):
                                    new_items = [k for k in sec["itemKeys"] if k != src_token]
                                    if len(new_items) != len(sec["itemKeys"]):
                                        sec["itemKeys"] = new_items
                                        scs_changed = True
                    if scs_changed:
                        _set_setting(owner_scope, "sidebar-custom-sections-v3", scs)

                g_conn.execute(
                    "DELETE FROM settings WHERE scope=? AND key=?",
                    (owner_scope, f"sidebar-project-expanded-v1-codex:{src_legacy_id}"),
                )

                ntpc = owner.get("new-task-project-by-computer")
                if isinstance(ntpc, dict):
                    ch = False
                    for k, v in list(ntpc.items()):
                        if v == src_legacy_id:
                            ntpc[k] = dst_legacy_id
                            ch = True
                    if ch:
                        _set_setting(owner_scope, "new-task-project-by-computer", ntpc)

                ntea = owner.get("new-task-execution-by-account-project")
                if isinstance(ntea, dict):
                    new_ntea = {k: v for k, v in ntea.items() if src_legacy_id not in k}
                    if len(new_ntea) != len(ntea):
                        _set_setting(owner_scope, "new-task-execution-by-account-project", new_ntea)
        elif creating_new and owner_scope:
            dst_token = f"codex:project:{dst_legacy_id}"
            uspo = owner.get("unified-sidebar-project-order-v1")
            if isinstance(uspo, list) and dst_token not in uspo:
                uspo = [dst_token] + uspo
                _set_setting(owner_scope, "unified-sidebar-project-order-v1", uspo)

        id_map_by_host[host_key] = host_map
        _set_setting("global", "local-projects", local_projects)
        _set_setting("global", "app-server-project-id-by-legacy-project-id-by-host", id_map_by_host)
        _set_setting("global", "project-order", proj_order)

        # Rewrite open tab routes for moved threads if they referenced source path
        for tid in user_tids:
            tkey = f"thread-tab-routes-v1:{tid}"
            row = g_conn.execute("SELECT value FROM settings WHERE scope='atom' AND key=?", (tkey,)).fetchone()
            if row:
                try:
                    val_obj = json.loads(row[0])
                    val_obj2, ch = _rewrite_json_paths(val_obj, src_norms, dst_win)
                    if ch:
                        _set_setting("atom", tkey, val_obj2)
                except ValueError:
                    pass

        details.append(f".codex-global-state.sqlite: 重绑 {len(user_tids)} 条主线程项目归属")
    finally:
        checkpoint_and_close(g_conn)

    # 3. Update sqlite/codex.db (+ codex-dev.db)
    for cat_name in ("codex.db", "codex-dev.db"):
        cat_db = data_dir / "sqlite" / cat_name
        if not cat_db.is_file():
            continue
        c_conn = sqlite3.connect(str(cat_db), timeout=10.0)
        try:
            cnt = 0
            for tid in all_tids:
                cur = c_conn.execute(
                    "UPDATE local_thread_catalog SET cwd=?, project_id=CASE WHEN project_id IS NOT NULL THEN ? ELSE NULL END "
                    "WHERE thread_id=? AND host_id='local'",
                    (dst_win, dst_as_id, tid),
                )
                cnt += cur.rowcount
            if cnt:
                details.append(f"sqlite/{cat_name}: 更新 {cnt} 条 local_thread_catalog 缓存")
        finally:
            checkpoint_and_close(c_conn)

    # 4. Patch rollout files (.jsonl & .jsonl.zst)
    patched_rollouts = 0
    for rf in plan.extra.get("rollout_files") or []:
        ok, warn = _patch_rollout_file(rf, src_norms, dst_win)
        if ok:
            patched_rollouts += 1
        if warn:
            warnings.append(warn)
    if patched_rollouts:
        details.append(f"rollout 文件: 更新 {patched_rollouts} 个会话文件的 cwd 元数据")

    # 5. Ensure config.toml trust entry
    if _ensure_config_toml_trusted(data_dir / "config.toml", dst_win):
        details.append(f"config.toml: 添加信任目录 [projects.'{dst_win}']")

    return MigrationResult(
        harness="codex",
        ok=True,
        moved_sessions=len(plan.sessions),
        moved_subagents=len(plan.subagent_sessions),
        details=details,
        warnings=warnings,
    )
