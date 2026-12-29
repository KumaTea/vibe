"""Antigravity project & conversation migration adapter.

Synchronizes all 5 Antigravity persistence layers atomically:
1. Project configs:    ~/.gemini/config/projects/<project_id>.json
2. Per-convo SQLite:   ~/.gemini/antigravity/conversations/<cid>.db (`trajectory_metadata_blob`)
3. Summary index DB:   ~/.gemini/antigravity/conversation_summaries.db (`conversation_summaries` + FTS5)
4. Hub proto cache:    ~/.gemini/antigravity/agyhub_summaries_proto.pb
5. Electron UI state:  %APPDATA%/Antigravity/app_storage.json
"""

from __future__ import annotations

import json
import sqlite3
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
    decode_file_uri,
    norm_path,
    open_sqlite_ro,
    parse_iso_ts,
    path_variants,
    to_file_uri_encoded,
    to_file_uri_unencoded,
    to_win_path,
)
from _proto import (
    ProtoField,
    decode_varint,
    encode_fields,
    get_bytes_field,
    make_string_field,
    parse_fields,
    set_bytes_field,
    set_string_field,
    transform_map_entries,
    transform_submessage,
)

DEFAULT_AGY_DIR = Path.home() / ".gemini" / "antigravity"
DEFAULT_PROJECTS_DIR = Path.home() / ".gemini" / "config" / "projects"
DEFAULT_APP_STORAGE = Path.home() / "AppData" / "Roaming" / "Antigravity" / "app_storage.json"


def _extract_project_uris(proj_json: dict[str, Any]) -> tuple[list[str], dict[str, Any] | None]:
    """Extract folder URIs and optional gitFolder metadata from ~/.gemini/config/projects/<id>.json."""
    uris: list[str] = []
    git_meta: dict[str, Any] | None = None
    resources = (proj_json.get("projectResources") or {}).get("resources") or []
    for res in resources:
        if not isinstance(res, dict):
            continue
        if isinstance(res.get("folderUri"), str):
            uris.append(res["folderUri"])
        elif isinstance(res.get("gitFolder"), dict):
            gf = res["gitFolder"]
            if isinstance(gf.get("folderUri"), str):
                uris.append(gf["folderUri"])
                git_meta = gf
    return uris, git_meta


def _extract_proto_timestamp(blob: bytes | None) -> float | None:
    """Decode google.protobuf.Timestamp {f1: seconds, f2: nanos}."""
    if not blob:
        return None
    secs = None
    nanos = 0
    try:
        for f in parse_fields(blob):
            if f.field_num == 1 and f.wire_type == 0:
                secs, _ = decode_varint(f.raw_value, 0)
            elif f.field_num == 2 and f.wire_type == 0:
                nanos, _ = decode_varint(f.raw_value, 0)
    except ValueError:
        return None
    if secs is None:
        return None
    return float(secs) + float(nanos) / 1e9


def _extract_created_at_from_raw_summary(raw_summary: bytes | None) -> float | None:
    if not raw_summary:
        return None
    try:
        # f7 in CascadeTrajectorySummary is createTime; fallback to f17.f2
        f7 = get_bytes_field(raw_summary, 7)
        ts = _extract_proto_timestamp(f7)
        if ts:
            return ts
        f17 = get_bytes_field(raw_summary, 17)
        if f17:
            return _extract_proto_timestamp(get_bytes_field(f17, 2))
    except ValueError:
        return None
    return None


def _build_workspace_proto(
    target_win: str,
    dst_proj: ProjectInfo | None,
    agy_dir: Path,
) -> bytes:
    """Build authentic protobuf Workspace message (`f1` in trajectory_metadata, `f9` in raw_summary).

    Prefers cloning `f1` from an existing conversation in `dst_proj` so git repo/remote/branch
    metadata matches Antigravity's native wire format byte-for-byte.
    """
    summary_db = agy_dir / "conversation_summaries.db"
    if dst_proj and summary_db.is_file():
        conn = open_sqlite_ro(summary_db)
        try:
            row = conn.execute(
                "SELECT conversation_id, raw_summary FROM conversation_summaries "
                "WHERE project_id=? AND raw_summary IS NOT NULL ORDER BY last_modified_time DESC LIMIT 1",
                (dst_proj.id,),
            ).fetchone()
        finally:
            conn.close()
        if row:
            sample_cid, sample_raw = row
            # Prefer per-conversation DB's trajectory_metadata_blob.f1
            sample_cdb = agy_dir / "conversations" / f"{sample_cid}.db"
            if sample_cdb.is_file():
                try:
                    c2 = open_sqlite_ro(sample_cdb)
                    try:
                        tmb = c2.execute(
                            "SELECT data FROM trajectory_metadata_blob WHERE id='main'"
                        ).fetchone()
                    finally:
                        c2.close()
                    if tmb and tmb[0]:
                        f1 = get_bytes_field(tmb[0], 1)
                        if f1:
                            return f1
                except (sqlite3.Error, ValueError):
                    pass
            if sample_raw:
                try:
                    f9 = get_bytes_field(sample_raw, 9)
                    if f9:
                        return f9
                except ValueError:
                    pass

    # Fallback: construct directly from target path + optional gitFolder config
    unencoded = to_file_uri_unencoded(target_win)
    git_meta = (dst_proj.extra.get("git_folder") if dst_proj else None) or None
    fields: list[ProtoField] = [make_string_field(1, unencoded)]
    if isinstance(git_meta, dict):
        fields.append(make_string_field(2, unencoded))
        branch = git_meta.get("defaultBranch") or "main"
        fields.append(make_string_field(4, str(branch)))
    else:
        fields.append(make_string_field(3, ""))
    return encode_fields(fields)


def _patch_trajectory_metadata(
    blob: bytes,
    workspace_proto: bytes,
    encoded_uri: str,
    target_project_id: str,
) -> bytes:
    out = set_bytes_field(blob, 1, workspace_proto, replace_all=True, insert_if_missing=True)
    out = set_string_field(out, 7, encoded_uri, replace_all=True, insert_if_missing=True)
    out = set_string_field(out, 18, target_project_id, replace_all=True, insert_if_missing=True)
    return out


def _patch_raw_summary(
    blob: bytes,
    workspace_proto: bytes,
    encoded_uri: str,
    target_project_id: str,
) -> bytes:
    out = set_bytes_field(blob, 9, workspace_proto, replace_all=True, insert_if_missing=True)
    out = transform_submessage(
        out,
        17,
        lambda tm: _patch_trajectory_metadata(tm, workspace_proto, encoded_uri, target_project_id),
    )
    return out


# ---------------------------------------------------------------- Public Adapter API

def is_available(
    agy_dir: Path = DEFAULT_AGY_DIR,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
) -> bool:
    return (agy_dir / "conversation_summaries.db").is_file() and projects_dir.is_dir()


def list_projects(
    agy_dir: Path = DEFAULT_AGY_DIR,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
) -> list[ProjectInfo]:
    if not is_available(agy_dir, projects_dir):
        return []

    counts: dict[str, int] = {}
    conn = open_sqlite_ro(agy_dir / "conversation_summaries.db")
    try:
        for pid, cnt in conn.execute(
            "SELECT project_id, COUNT(*) FROM conversation_summaries "
            "WHERE parent_conversation_id='' GROUP BY project_id"
        ):
            counts[pid] = cnt
    finally:
        conn.close()

    projects: list[ProjectInfo] = []
    for pfile in sorted(projects_dir.glob("*.json")):
        try:
            data = json.loads(pfile.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        pid = str(data.get("id") or pfile.stem)
        uris, git_meta = _extract_project_uris(data)
        win_paths = [to_win_path(decode_file_uri(u)) for u in uris if u]
        projects.append(
            ProjectInfo(
                harness="agy",
                id=pid,
                name=str(data.get("name") or (Path(win_paths[0]).name if win_paths else pid)),
                paths=win_paths,
                session_count=counts.get(pid, 0),
                extra={"json_path": pfile, "git_folder": git_meta, "raw": data},
            )
        )
    return projects


def find_project_by_path(
    path_str: str,
    agy_dir: Path = DEFAULT_AGY_DIR,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
) -> ProjectInfo | None:
    targets = path_variants(path_str)
    for p in list_projects(agy_dir, projects_dir):
        for r in p.paths:
            if norm_path(r) in targets:
                return p
    return None


def list_sessions(
    project: ProjectInfo | None = None,
    workspace_path: str | None = None,
    agy_dir: Path = DEFAULT_AGY_DIR,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
) -> tuple[list[SessionInfo], list[SessionInfo]]:
    """Return (top_level_sessions, child_subagent_sessions) sorted by created_at."""
    if not is_available(agy_dir, projects_dir):
        return [], []

    target_norms: set[str] = set()
    if project:
        for r in project.paths:
            target_norms.update(path_variants(r))
    if workspace_path:
        target_norms.update(path_variants(workspace_path))

    conn = open_sqlite_ro(agy_dir / "conversation_summaries.db")
    try:
        parent_map: dict[str, str] = {}
        try:
            for cid, pid in conn.execute("SELECT conversation_id, parent_id FROM conversation_parents"):
                parent_map[cid] = pid
        except sqlite3.Error:
            pass

        rows = conn.execute(
            """
            SELECT conversation_id, title, last_modified_time, workspace_uris,
                   project_id, parent_conversation_id, raw_summary
            FROM conversation_summaries
            """
        ).fetchall()
    finally:
        conn.close()

    all_by_id: dict[str, SessionInfo] = {}
    children_of: dict[str, list[str]] = {}
    matched_top_ids: set[str] = set()
    matched_any_ids: set[str] = set()

    for cid, title, lmt, wuris_s, pid, parent_cid, raw_summary in rows:
        parent = parent_cid or parent_map.get(cid, "")
        try:
            uris = json.loads(wuris_s or "[]")
        except ValueError:
            uris = []
        win_paths = [to_win_path(decode_file_uri(u)) for u in uris if isinstance(u, str) and u]
        created = _extract_created_at_from_raw_summary(raw_summary) or parse_iso_ts(lmt)
        updated = parse_iso_ts(lmt)

        sinfo = SessionInfo(
            harness="agy",
            id=cid,
            title=(title or "").strip(),
            created_at=created,
            updated_at=updated,
            project_id=pid or "",
            cwd=win_paths[0] if win_paths else "",
            is_subagent=bool(parent),
            parent_id=parent,
        )
        all_by_id[cid] = sinfo
        if parent:
            children_of.setdefault(parent, []).append(cid)

        in_proj = (project is not None and pid == project.id) or (
            project is None and any(norm_path(wp) in target_norms for wp in win_paths)
        )
        if in_proj:
            matched_any_ids.add(cid)
            if not parent:
                matched_top_ids.add(cid)

    def _collect_descendants(root_cid: str) -> list[str]:
        out: list[str] = []
        stack = list(children_of.get(root_cid, []))
        seen: set[str] = {root_cid}
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            out.append(cur)
            stack.extend(children_of.get(cur, []))
        return out

    top_sessions: list[SessionInfo] = []
    sub_id_set: set[str] = set()
    for cid in matched_top_ids:
        s = all_by_id[cid]
        desc = _collect_descendants(cid)
        s.subagent_ids = desc
        sub_id_set.update(desc)
        top_sessions.append(s)

    # Also include any orphan subagent whose project_id matched even if parent wasn't matched
    for cid in matched_any_ids:
        if cid not in matched_top_ids and cid not in sub_id_set:
            sub_id_set.add(cid)

    sub_sessions = [all_by_id[cid] for cid in sub_id_set if cid in all_by_id]
    top_sessions.sort(key=lambda s: (s.created_at or 0.0, s.id))
    sub_sessions.sort(key=lambda s: (s.created_at or 0.0, s.id))
    return top_sessions, sub_sessions


def build_plan(
    src_path: str,
    dst_path: str,
    *,
    mode: str = "merge",
    selected_ids: set[str] | None = None,
    create_target: bool = False,
    target_name: str | None = None,
    agy_dir: Path = DEFAULT_AGY_DIR,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
    app_storage_path: Path = DEFAULT_APP_STORAGE,
) -> MigrationPlan:
    dst_win = to_win_path(dst_path)
    resolved_target_name = (target_name or "").strip() or Path(dst_win).name
    src_proj = find_project_by_path(src_path, agy_dir, projects_dir)
    dst_proj = find_project_by_path(dst_path, agy_dir, projects_dir)

    plan = MigrationPlan(
        harness="agy",
        mode=mode,
        src_project=src_proj,
        dst_project=dst_proj,
        target_cwd=dst_win,
        create_target=create_target,
        target_name=resolved_target_name,
    )

    if not is_available(agy_dir, projects_dir):
        plan.warnings.append("未检测到 Antigravity 本地数据目录或数据库。")
        return plan

    if src_proj is None:
        top_all, sub_all = list_sessions(None, src_path, agy_dir, projects_dir)
        if not top_all and not sub_all:
            return plan
    else:
        top_all, sub_all = list_sessions(src_proj, src_path, agy_dir, projects_dir)

    if dst_proj is None and not create_target:
        plan.needs_target_creation = True
        picked = top_all if mode == "merge" else [s for s in top_all if selected_ids and s.id in selected_ids]
        sub_by_id = {s.id: s for s in sub_all}
        picked_sub_ids = {sid for s in picked for sid in s.subagent_ids} if mode == "pick" else {s.id for s in sub_all}
        plan.sessions = picked
        plan.subagent_sessions = [sub_by_id[i] for i in picked_sub_ids if i in sub_by_id]
        plan.warnings.append(
            f"目标项目 {dst_win} 在 Antigravity 中尚未注册（默认可新建为 '{resolved_target_name}'，或加 --create-target）。"
        )
        return plan

    if dst_proj and src_proj and dst_proj.id == src_proj.id:
        plan.warnings.append("源项目与目标项目相同，跳过。")
        return plan

    if mode == "pick":
        if selected_ids is None:
            selected_ids = set()
        picked = [s for s in top_all if s.id in selected_ids]
        picked_sub_ids: set[str] = set()
        for s in picked:
            picked_sub_ids.update(s.subagent_ids)
        sub_by_id = {s.id: s for s in sub_all}
        plan.sessions = picked
        plan.subagent_sessions = [sub_by_id[i] for i in picked_sub_ids if i in sub_by_id]
    else:
        plan.sessions = top_all
        plan.subagent_sessions = sub_all

    if not plan.has_work:
        return plan

    files: list[Path] = [agy_dir / "conversation_summaries.db"]
    hub_pb = agy_dir / "agyhub_summaries_proto.pb"
    if hub_pb.is_file():
        files.append(hub_pb)
    if app_storage_path.is_file():
        files.append(app_storage_path)
    if mode == "merge" and src_proj:
        src_json = src_proj.extra.get("json_path")
        if isinstance(src_json, Path) and src_json.is_file():
            files.append(src_json)

    conv_dbs: list[Path] = []
    for s in plan.sessions + plan.subagent_sessions:
        cdb = agy_dir / "conversations" / f"{s.id}.db"
        if cdb.is_file():
            conv_dbs.append(cdb)
            files.append(cdb)

    plan.files_to_backup = files
    plan.extra["conv_dbs"] = conv_dbs

    if dst_proj is None and create_target:
        plan.actions.append(f"新建 Antigravity 目标项目 '{resolved_target_name}' ({dst_win})")
    plan.actions.append(
        f"迁移 {len(plan.sessions)} 条主会话 + {len(plan.subagent_sessions)} 条子 Agent 会话 → "
        f"{dst_proj.name if dst_proj else resolved_target_name} ({dst_win})"
    )
    plan.actions.append(
        f"同步更新 {len(conv_dbs)} 个单会话 .db (trajectory_metadata_blob)、"
        "conversation_summaries.db (表列 + raw_summary + FTS5)、agyhub_summaries_proto.pb"
    )
    if mode == "merge" and src_proj:
        plan.actions.append(
            f"删除源项目配置 {src_proj.id}.json 并清理 app_storage.json 侧边栏顺序"
        )
    return plan


def apply_plan(
    plan: MigrationPlan,
    backup: BackupManager,
    agy_dir: Path = DEFAULT_AGY_DIR,
    projects_dir: Path = DEFAULT_PROJECTS_DIR,
    app_storage_path: Path = DEFAULT_APP_STORAGE,
) -> MigrationResult:
    if not plan.has_work:
        return MigrationResult(harness="agy", ok=True, details=["无需修改"])
    if plan.dst_project is None and not plan.create_target:
        return MigrationResult(harness="agy", ok=False, error="目标项目不存在且未启用 --create-target")

    for f in plan.files_to_backup:
        backup.backup_file(f)

    dst_win = plan.target_cwd
    encoded_uri = to_file_uri_encoded(dst_win)
    dst_folder_name = Path(dst_win).name

    creating_new = plan.dst_project is None
    if creating_new:
        dst_id = str(uuid.uuid4())
        dst_name = (plan.target_name or "").strip() or dst_folder_name
        is_git = (Path(dst_win) / ".git").exists()
        resource = (
            {"gitFolder": {"folderUri": encoded_uri, "defaultBranch": "main"}}
            if is_git
            else {"folderUri": encoded_uri}
        )
        new_proj_json = {
            "id": dst_id,
            "name": dst_name,
            "projectResources": {"resources": [resource]},
            "permissionGrants": {"v2Migrated": True},
            "settings": {},
            "isWorkspaceOnly": False,
        }
        new_proj_path = projects_dir / f"{dst_id}.json"
        new_proj_path.write_text(json.dumps(new_proj_json, ensure_ascii=False, indent=2), encoding="utf-8")
        backup.record_created(new_proj_path)
        dst_proj_eff = ProjectInfo(
            harness="agy",
            id=dst_id,
            name=dst_name,
            paths=[dst_win],
            extra={"git_folder": resource.get("gitFolder")},
        )
    else:
        assert plan.dst_project is not None
        dst_proj_eff = plan.dst_project
        dst_id = dst_proj_eff.id
        dst_name = dst_proj_eff.name

    workspace_proto = _build_workspace_proto(dst_win, dst_proj_eff, agy_dir)
    all_conv_ids = [s.id for s in plan.sessions + plan.subagent_sessions]
    all_conv_id_set = set(all_conv_ids)
    details: list[str] = []

    # 1. Patch each per-conversation DB (trajectory_metadata_blob)
    patched_cdb = 0
    for cid in all_conv_ids:
        cdb = agy_dir / "conversations" / f"{cid}.db"
        if not cdb.is_file():
            continue
        conn = sqlite3.connect(str(cdb), timeout=10.0)
        try:
            row = conn.execute("SELECT data FROM trajectory_metadata_blob WHERE id='main'").fetchone()
            if row and row[0]:
                new_blob = _patch_trajectory_metadata(row[0], workspace_proto, encoded_uri, dst_id)
                conn.execute("UPDATE trajectory_metadata_blob SET data=? WHERE id='main'", (new_blob,))
                patched_cdb += 1
        finally:
            checkpoint_and_close(conn)
    details.append(f"conversations/*.db: 更新 {patched_cdb} 个单会话 trajectory_metadata_blob")

    # 2. Patch conversation_summaries.db (conversation_summaries + conversations_fts)
    summary_db = agy_dir / "conversation_summaries.db"
    conn = sqlite3.connect(str(summary_db), timeout=10.0)
    try:
        patched_sum = 0
        patched_fts = 0
        wuris_json = json.dumps([encoded_uri], ensure_ascii=False)
        for cid in all_conv_ids:
            row = conn.execute(
                "SELECT raw_summary FROM conversation_summaries WHERE conversation_id=?", (cid,)
            ).fetchone()
            if not row:
                continue
            raw_sum = row[0]
            new_raw = (
                _patch_raw_summary(raw_sum, workspace_proto, encoded_uri, dst_id)
                if raw_sum
                else raw_sum
            )
            conn.execute(
                "UPDATE conversation_summaries SET project_id=?, workspace_uris=?, raw_summary=? "
                "WHERE conversation_id=?",
                (dst_id, wuris_json, new_raw, cid),
            )
            patched_sum += 1

            # Update FTS5 metadata row (chunk_index = -1)
            fts_rows = conn.execute(
                "SELECT rowid FROM conversations_fts WHERE conversation_id=? AND chunk_index=-1",
                (cid,),
            ).fetchall()
            for (rid,) in fts_rows:
                conn.execute(
                    "UPDATE conversations_fts SET workspace=?, project=? WHERE rowid=?",
                    (dst_folder_name, dst_name, rid),
                )
                patched_fts += 1
        details.append(f"conversation_summaries.db: 更新 {patched_sum} 条摘要 + {patched_fts} 条 FTS5 索引")
    finally:
        checkpoint_and_close(conn)

    # 3. Patch agyhub_summaries_proto.pb
    hub_pb = agy_dir / "agyhub_summaries_proto.pb"
    if hub_pb.is_file() and all_conv_id_set:
        orig_blob = hub_pb.read_bytes()
        new_blob, pb_cnt = transform_map_entries(
            orig_blob,
            1,
            lambda k: k in all_conv_id_set,
            lambda _k, v: _patch_raw_summary(v, workspace_proto, encoded_uri, dst_id),
        )
        if new_blob != orig_blob:
            tmp = hub_pb.with_name(hub_pb.name + ".hm_tmp")
            tmp.write_bytes(new_blob)
            tmp.replace(hub_pb)
        details.append(f"agyhub_summaries_proto.pb: 更新 {pb_cnt} 条缓存摘要")

    # 4. Whole-project merge cleanup (source project json + app_storage.json)
    if plan.mode == "merge" and plan.src_project:
        src_id = plan.src_project.id
        src_json = plan.src_project.extra.get("json_path")
        if isinstance(src_json, Path) and src_json.is_file():
            src_json.unlink()
            details.append(f"删除源项目配置 {src_json.name}")

        if app_storage_path.is_file():
            storage = json.loads(app_storage_path.read_text(encoding="utf-8"))
            changed_ui = False

            for list_key in ("projectsOrder", "sidebar_collapsed_sections"):
                raw_val = storage.get(list_key)
                if isinstance(raw_val, str):
                    try:
                        arr = json.loads(raw_val)
                        if isinstance(arr, list):
                            new_arr = [x for x in arr if x != src_id]
                            if creating_new and list_key == "projectsOrder" and dst_id not in new_arr:
                                new_arr.insert(0, dst_id)
                            if new_arr != arr:
                                storage[list_key] = json.dumps(new_arr, separators=(",", ":"))
                                changed_ui = True
                    except ValueError:
                        pass

            ssd_raw = storage.get("sidebar_section_display")
            if isinstance(ssd_raw, str):
                try:
                    ssd = json.loads(ssd_raw)
                    only_few = ssd.get("onlyShowFirstFewConvos") if isinstance(ssd, dict) else None
                    if isinstance(only_few, dict) and src_id in only_few:
                        del only_few[src_id]
                        storage["sidebar_section_display"] = json.dumps(ssd, separators=(",", ":"))
                        changed_ui = True
                except ValueError:
                    pass

            for ref_key in ("new-convo-last-selected-project", "lastCreatedProjectId"):
                if storage.get(ref_key) == src_id:
                    storage[ref_key] = dst_id
                    changed_ui = True

            if changed_ui:
                tmp = app_storage_path.with_name(app_storage_path.name + ".hm_tmp")
                tmp.write_text(json.dumps(storage, ensure_ascii=False, indent=2), encoding="utf-8")
                tmp.replace(app_storage_path)
                details.append("app_storage.json: 清理源项目侧边栏顺序与引用")
    elif creating_new and app_storage_path.is_file():
        storage = json.loads(app_storage_path.read_text(encoding="utf-8"))
        raw_val = storage.get("projectsOrder")
        if isinstance(raw_val, str):
            try:
                arr = json.loads(raw_val)
                if isinstance(arr, list) and dst_id not in arr:
                    arr.insert(0, dst_id)
                    storage["projectsOrder"] = json.dumps(arr, separators=(",", ":"))
                    tmp = app_storage_path.with_name(app_storage_path.name + ".hm_tmp")
                    tmp.write_text(json.dumps(storage, ensure_ascii=False, indent=2), encoding="utf-8")
                    tmp.replace(app_storage_path)
            except ValueError:
                pass

    return MigrationResult(
        harness="agy",
        ok=True,
        moved_sessions=len(plan.sessions),
        moved_subagents=len(plan.subagent_sessions),
        details=details,
    )
