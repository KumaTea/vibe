"""WorkBuddy project (Space) & session migration adapter.

Updates:
1. ~/.workbuddy/workbuddy.db (`sessions`, `spaces`, `space_folders`, `workspaces`)
2. ~/.workbuddy/projects/<cwd-slug>/<session_id>* (moves session JSONL/dirs into target slug dir)
3. ~/.workbuddy/space-history/conversations/<session_id>.json (appends migration event if present)
4. ~/.workbuddy/<user_uuid>/sidebar-list-snapshot.json (invalidates stale UI cache)
"""

from __future__ import annotations

import json
import shutil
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
    to_posix_path,
    to_win_path,
    wb_cwd_to_slug,
)

DEFAULT_DATA_DIR = Path.home() / ".workbuddy"


def is_available(data_dir: Path = DEFAULT_DATA_DIR) -> bool:
    return (data_dir / "workbuddy.db").is_file()


def _find_sidebar_snapshots(data_dir: Path) -> list[Path]:
    return [p for p in data_dir.glob("*/sidebar-list-snapshot.json") if p.is_file()]


def _find_session_entries(projects_dir: Path, sid: str, cwd: str) -> list[Path]:
    """Locate all files/dirs belonging to `sid` under ~/.workbuddy/projects/<slug>/."""
    if not projects_dir.is_dir():
        return []
    found: list[Path] = []
    # Check expected slug dir first
    if cwd:
        slug_dir = projects_dir / wb_cwd_to_slug(cwd, projects_dir)
        if slug_dir.is_dir():
            for entry in slug_dir.iterdir():
                if entry.name == sid or entry.name.startswith(sid + "."):
                    found.append(entry)
    if found:
        return found
    # Fallback scan across all slug dirs
    for slug_dir in projects_dir.iterdir():
        if not slug_dir.is_dir():
            continue
        for entry in slug_dir.iterdir():
            if entry.name == sid or entry.name.startswith(sid + "."):
                found.append(entry)
        if found:
            return found
    return []


def list_projects(data_dir: Path = DEFAULT_DATA_DIR) -> list[ProjectInfo]:
    if not is_available(data_dir):
        return []
    conn = open_sqlite_ro(data_dir / "workbuddy.db")
    try:
        rows = conn.execute(
            "SELECT id, name, primary_folder_path, create_folder_path, user_id, device_id "
            "FROM spaces WHERE deleted_at = -1 ORDER BY sort_order, created_at"
        ).fetchall()
        projects: list[ProjectInfo] = []
        for sid, name, primary, create_p, uid, did in rows:
            folders = [
                r[0]
                for r in conn.execute(
                    "SELECT path FROM space_folders WHERE space_id=? ORDER BY sort_order", (sid,)
                )
            ]
            paths: list[str] = []
            seen: set[str] = set()
            for candidate in [primary, create_p, *folders]:
                if candidate:
                    wp = to_win_path(candidate)
                    nk = norm_path(wp)
                    if nk not in seen:
                        seen.add(nk)
                        paths.append(wp)
            # Infer path from active sessions if space has no folder bound (e.g. legacy space)
            if not paths:
                scwd = conn.execute(
                    "SELECT cwd FROM sessions WHERE space_id=? AND deleted_at IS NULL AND cwd != '' "
                    "ORDER BY updated_at DESC LIMIT 1",
                    (sid,),
                ).fetchone()
                if scwd and scwd[0]:
                    paths.append(to_win_path(scwd[0]))

            cnt = conn.execute(
                "SELECT COUNT(*) FROM sessions WHERE space_id=? AND deleted_at IS NULL", (sid,)
            ).fetchone()[0]
            projects.append(
                ProjectInfo(
                    harness="wb",
                    id=sid,
                    name=name or (Path(paths[0]).name if paths else sid),
                    paths=paths,
                    session_count=cnt,
                    extra={"user_id": uid, "device_id": did},
                )
            )
        return projects
    finally:
        conn.close()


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
    if not is_available(data_dir):
        return [], []
    target_norms: set[str] = set()
    if project:
        for r in project.paths:
            target_norms.update(path_variants(r))
    if workspace_path:
        target_norms.update(path_variants(workspace_path))

    conn = open_sqlite_ro(data_dir / "workbuddy.db")
    try:
        rows = conn.execute(
            "SELECT id, cwd, title, custom_title, created_at, updated_at, space_id "
            "FROM sessions WHERE deleted_at IS NULL"
        ).fetchall()
    finally:
        conn.close()

    sessions: list[SessionInfo] = []
    for sid, cwd, title, custom_title, cat, uat, space_id in rows:
        in_scope = (project is not None and space_id == project.id) or (
            target_norms and norm_path(cwd) in target_norms
        )
        if not in_scope:
            continue
        cat_s = float(cat) / 1000.0 if (cat and cat > 1e12) else (float(cat) if cat else None)
        uat_s = float(uat) / 1000.0 if (uat and uat > 1e12) else (float(uat) if uat else None)
        sessions.append(
            SessionInfo(
                harness="wb",
                id=sid,
                title=(custom_title or title or "").strip(),
                created_at=cat_s,
                updated_at=uat_s,
                project_id=space_id or "",
                cwd=cwd or "",
            )
        )
    sessions.sort(key=lambda s: (s.created_at or 0.0, s.id))
    return sessions, []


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
        harness="wb",
        mode=mode,
        src_project=src_proj,
        dst_project=dst_proj,
        target_cwd=dst_win,
        create_target=create_target,
        target_name=resolved_target_name,
    )

    if not is_available(data_dir):
        plan.warnings.append("未检测到 WorkBuddy 本地数据库。")
        return plan

    u_all, _ = list_sessions(src_proj, src_path, data_dir)
    if src_proj is None and not u_all:
        return plan

    if dst_proj is None and not create_target:
        plan.needs_target_creation = True
        plan.sessions = u_all if mode == "merge" else [s for s in u_all if selected_ids and s.id in selected_ids]
        plan.warnings.append(
            f"目标空间 {dst_win} 在 WorkBuddy 中尚未创建（默认可新建为 '{resolved_target_name}'，或加 --create-target）。"
        )
        return plan

    if dst_proj and src_proj and dst_proj.id == src_proj.id:
        plan.warnings.append("源空间与目标空间相同，跳过。")
        return plan

    if mode == "pick":
        picked = [s for s in u_all if selected_ids and s.id in selected_ids]
        plan.sessions = picked
    else:
        plan.sessions = u_all

    if not plan.has_work:
        return plan

    files: list[Path] = [data_dir / "workbuddy.db"]
    files.extend(_find_sidebar_snapshots(data_dir))
    for s in plan.sessions:
        sh_conv = data_dir / "space-history" / "conversations" / f"{s.id}.json"
        if sh_conv.is_file():
            files.append(sh_conv)

    plan.files_to_backup = files

    projects_dir = data_dir / "projects"
    target_slug = wb_cwd_to_slug(dst_win, projects_dir)
    plan.extra["target_slug"] = target_slug

    if dst_proj is None and create_target:
        plan.actions.append(f"新建 WorkBuddy 目标空间 '{resolved_target_name}' ({dst_win})")
    plan.actions.append(
        f"迁移 {len(plan.sessions)} 条会话 (sessions.space_id + cwd={to_posix_path(dst_win)}) "
        f"并移动 projects/<slug>/ 会话文件至 projects/{target_slug}/"
    )
    if mode == "merge" and src_proj:
        plan.actions.append(f"软删除源空间 '{src_proj.name}' ({src_proj.id}) 并清理侧边栏快照缓存")
    return plan


def apply_plan(
    plan: MigrationPlan,
    backup: BackupManager,
    data_dir: Path = DEFAULT_DATA_DIR,
) -> MigrationResult:
    if not plan.has_work:
        return MigrationResult(harness="wb", ok=True, details=["无需修改"])
    if plan.dst_project is None and not plan.create_target:
        return MigrationResult(harness="wb", ok=False, error="目标空间不存在且未启用 --create-target")

    for f in plan.files_to_backup:
        backup.backup_file(f)

    dst_win = plan.target_cwd
    dst_posix = to_posix_path(dst_win)
    now_ms = int(time.time() * 1000)
    details: list[str] = []

    conn = sqlite3.connect(str(data_dir / "workbuddy.db"), timeout=10.0)
    try:
        creating_new = plan.dst_project is None
        if creating_new:
            dst_space_id = str(uuid.uuid4())
            # Reuse user_id / device_id from existing spaces or device-id file
            row = conn.execute("SELECT user_id, device_id FROM spaces LIMIT 1").fetchone()
            uid = row[0] if row else "local"
            did = row[1] if row else (
                (data_dir / "device-id").read_text(encoding="utf-8").strip()
                if (data_dir / "device-id").is_file()
                else ""
            )
            dst_name = (plan.target_name or "").strip() or Path(dst_win).name
            conn.execute(
                "INSERT INTO spaces (id, user_id, device_id, name, primary_folder_path, create_folder_path, "
                "pinned, sort_order, status, transport, deleted_at, created_at, updated_at, last_activity_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 0, 0, 'active', 'local', -1, ?, ?, ?)",
                (dst_space_id, uid, did, dst_name, dst_win, dst_win, now_ms, now_ms, now_ms),
            )
            conn.execute(
                "INSERT OR IGNORE INTO space_folders (space_id, path, sort_order, type) VALUES (?, ?, 0, 'local')",
                (dst_space_id, dst_win),
            )
        else:
            assert plan.dst_project is not None
            dst_space_id = plan.dst_project.id

        # Update sessions
        moved_db = 0
        for s in plan.sessions:
            cur = conn.execute(
                "UPDATE sessions SET space_id=?, cwd=? WHERE id=?",
                (dst_space_id, dst_posix, s.id),
            )
            moved_db += cur.rowcount

        conn.execute(
            "INSERT INTO workspaces (path, last_opened_at) VALUES (?, ?) "
            "ON CONFLICT(path) DO UPDATE SET last_opened_at = MAX(last_opened_at, excluded.last_opened_at)",
            (dst_win, now_ms),
        )

        if plan.mode == "merge" and plan.src_project:
            conn.execute(
                "UPDATE spaces SET deleted_at=?, updated_at=? WHERE id=?",
                (now_ms, now_ms, plan.src_project.id),
            )
            details.append(f"workbuddy.db: 更新 {moved_db} 条会话并软删除源空间 {plan.src_project.id}")
        else:
            details.append(f"workbuddy.db: 更新 {moved_db} 条会话")
    finally:
        checkpoint_and_close(conn)

    # Move per-session files under ~/.workbuddy/projects/<slug>/
    projects_dir = data_dir / "projects"
    target_slug = plan.extra.get("target_slug") or wb_cwd_to_slug(dst_win, projects_dir)
    target_dir = projects_dir / target_slug
    moved_files = 0
    for s in plan.sessions:
        entries = _find_session_entries(projects_dir, s.id, s.cwd)
        for src_entry in entries:
            if norm_path(src_entry.parent) == norm_path(target_dir):
                continue
            target_dir.mkdir(parents=True, exist_ok=True)
            dst_entry = target_dir / src_entry.name
            if dst_entry.exists():
                continue
            shutil.move(str(src_entry), str(dst_entry))
            backup.record_move(src_entry, dst_entry)
            moved_files += 1
    if moved_files:
        details.append(f"projects/{target_slug}/: 移动 {moved_files} 个会话文件/目录")

    # Append migration history to space-history/conversations/<sid>.json
    for s in plan.sessions:
        sh_conv = data_dir / "space-history" / "conversations" / f"{s.id}.json"
        if sh_conv.is_file():
            try:
                obj = json.loads(sh_conv.read_text(encoding="utf-8"))
                hist = obj.setdefault("spaceIdHistory", [])
                if isinstance(hist, list):
                    hist.append({"spaceId": dst_space_id, "at": now_ms, "reason": "harness-mover"})
                    tmp = sh_conv.with_name(sh_conv.name + ".hm_tmp")
                    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
                    tmp.replace(sh_conv)
            except (OSError, ValueError):
                pass

    # Invalidate sidebar snapshot caches so WorkBuddy rebuilds fresh state on startup
    for snap in _find_sidebar_snapshots(data_dir):
        if snap.is_file():
            snap.unlink()
            details.append(f"清理侧边栏缓存 {snap.name}（重启自动重建）")

    return MigrationResult(
        harness="wb",
        ok=True,
        moved_sessions=len(plan.sessions),
        moved_subagents=0,
        details=details,
    )
