"""Unit and isolated end-to-end tests for harness-mover (never mutates live data)."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import agy
import codex
import wb
from _common import BackupManager, _parse_selection_expr, to_file_uri_encoded, to_win_extended_path
from _proto import encode_fields, get_bytes_field, get_string_field, parse_fields


def _copy_sqlite(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    for suf in ("-wal", "-shm"):
        sib = Path(str(src) + suf)
        if sib.is_file():
            shutil.copy2(sib, Path(str(dst) + suf))


class ProtoTests(unittest.TestCase):
    def test_roundtrip_real_agyhub_proto(self) -> None:
        pb = agy.DEFAULT_AGY_DIR / "agyhub_summaries_proto.pb"
        if not pb.is_file():
            self.skipTest("No live agyhub_summaries_proto.pb")
        raw = pb.read_bytes()
        fields = parse_fields(raw)
        self.assertGreater(len(fields), 0)
        self.assertEqual(encode_fields(fields), raw)

    def test_selection_parser(self) -> None:
        self.assertEqual(_parse_selection_expr("1,3-5", 6), {1, 3, 4, 5})
        self.assertEqual(_parse_selection_expr("2 4", 5), {2, 4})
        self.assertIsNone(_parse_selection_expr("0", 5))
        self.assertIsNone(_parse_selection_expr("3-2", 5))
        self.assertIsNone(_parse_selection_expr("abc", 5))


LIVE_SRC = os.environ.get("HARNESS_MOVER_TEST_SRC", r"C:\work\demo-src")
LIVE_DST = os.environ.get("HARNESS_MOVER_TEST_DST", r"D:\work\demo-dst")


class AntigravityIsolatedTests(unittest.TestCase):
    def test_merge_project_into_target_and_rollback(self) -> None:
        if not agy.is_available():
            self.skipTest("Antigravity data not present")
        src_proj = agy.find_project_by_path(LIVE_SRC)
        dst_proj = agy.find_project_by_path(LIVE_DST)
        if not src_proj or not dst_proj:
            self.skipTest("HARNESS_MOVER_TEST_SRC/DST projects not present in live Antigravity")

        with tempfile.TemporaryDirectory(prefix="hm_agy_test_") as td:
            tmp = Path(td)
            t_agy = tmp / "antigravity"
            t_proj = tmp / "projects"
            t_app = tmp / "app_storage.json"
            t_bak = tmp / "backups"
            (t_agy / "conversations").mkdir(parents=True)
            t_proj.mkdir(parents=True)

            _copy_sqlite(agy.DEFAULT_AGY_DIR / "conversation_summaries.db", t_agy / "conversation_summaries.db")
            shutil.copy2(agy.DEFAULT_AGY_DIR / "agyhub_summaries_proto.pb", t_agy / "agyhub_summaries_proto.pb")
            shutil.copy2(agy.DEFAULT_APP_STORAGE, t_app)
            for pf in agy.DEFAULT_PROJECTS_DIR.glob("*.json"):
                shutil.copy2(pf, t_proj / pf.name)

            # Copy all source + target per-conversation DBs
            src_top, src_sub = agy.list_sessions(src_proj, LIVE_SRC)
            dst_top, _ = agy.list_sessions(dst_proj, LIVE_DST)
            moved_ids = [s.id for s in src_top + src_sub]
            self.assertGreater(len(src_top), 0)
            for s in src_top + src_sub + dst_top[:1]:
                cdb = agy.DEFAULT_AGY_DIR / "conversations" / f"{s.id}.db"
                if cdb.is_file():
                    _copy_sqlite(cdb, t_agy / "conversations" / f"{s.id}.db")

            orig_pb_bytes = (t_agy / "agyhub_summaries_proto.pb").read_bytes()

            plan = agy.build_plan(
                LIVE_SRC,
                LIVE_DST,
                mode="merge",
                agy_dir=t_agy,
                projects_dir=t_proj,
                app_storage_path=t_app,
            )
            self.assertEqual(len(plan.sessions), len(src_top))
            self.assertEqual(len(plan.subagent_sessions), len(src_sub))

            bm = BackupManager("test_agy", backup_root=t_bak)
            bm.start(["agy"], {"test": True})
            res = agy.apply_plan(plan, bm, agy_dir=t_agy, projects_dir=t_proj, app_storage_path=t_app)
            self.assertTrue(res.ok)

            # 1. Source project json deleted
            self.assertFalse((t_proj / f"{src_proj.id}.json").exists())
            self.assertTrue((t_proj / f"{dst_proj.id}.json").exists())

            # 2. Per-conversation DBs updated with target project_id & URI
            expected_uri = to_file_uri_encoded(LIVE_DST)
            expected_unencoded = agy.to_file_uri_unencoded(LIVE_DST)
            for cid in moved_ids:
                cdb = t_agy / "conversations" / f"{cid}.db"
                conn = sqlite3.connect(str(cdb))
                blob = conn.execute("SELECT data FROM trajectory_metadata_blob WHERE id='main'").fetchone()[0]
                conn.close()
                self.assertEqual(get_string_field(blob, 18), dst_proj.id)
                self.assertEqual(get_string_field(blob, 7), expected_uri)
                f1 = get_bytes_field(blob, 1)
                self.assertIsNotNone(f1)
                self.assertEqual(get_string_field(f1, 1), expected_unencoded)

            # 3. conversation_summaries.db + FTS5 updated
            conn = sqlite3.connect(str(t_agy / "conversation_summaries.db"))
            for cid in moved_ids:
                pid, wuris, raw_s = conn.execute(
                    "SELECT project_id, workspace_uris, raw_summary FROM conversation_summaries WHERE conversation_id=?",
                    (cid,),
                ).fetchone()
                self.assertEqual(pid, dst_proj.id)
                self.assertEqual(json.loads(wuris), [expected_uri])
                f17 = get_bytes_field(raw_s, 17)
                self.assertEqual(get_string_field(f17, 18), dst_proj.id)
            fts_row = conn.execute(
                "SELECT workspace, project FROM conversations_fts WHERE conversation_id=? AND chunk_index=-1",
                (src_top[0].id,),
            ).fetchone()
            self.assertEqual(fts_row, (Path(LIVE_DST).name, dst_proj.name))
            conn.close()

            # 4. agyhub_summaries_proto.pb updated and still valid protobuf
            new_pb_bytes = (t_agy / "agyhub_summaries_proto.pb").read_bytes()
            self.assertNotEqual(new_pb_bytes, orig_pb_bytes)
            self.assertEqual(encode_fields(parse_fields(new_pb_bytes)), new_pb_bytes)

            # 5. app_storage.json cleaned
            st = json.loads(t_app.read_text(encoding="utf-8"))
            self.assertNotIn(src_proj.id, json.loads(st["projectsOrder"]))

            # 6. Rollback restores everything cleanly
            self.assertTrue(BackupManager.restore(bm.snapshot_dir, skip_process_check=True))
            self.assertTrue((t_proj / f"{src_proj.id}.json").is_file())
            self.assertEqual((t_agy / "agyhub_summaries_proto.pb").read_bytes(), orig_pb_bytes)


class CodexIsolatedTests(unittest.TestCase):
    def test_merge_project_with_create_target_and_rollback(self) -> None:
        if not codex.is_available():
            self.skipTest("Codex data not present")
        src_proj = codex.find_project_by_path(LIVE_SRC)
        if not src_proj:
            self.skipTest("HARNESS_MOVER_TEST_SRC project not present in live Codex")

        with tempfile.TemporaryDirectory(prefix="hm_codex_test_") as td:
            tmp = Path(td)
            t_codex = tmp / ".codex"
            t_bak = tmp / "backups"
            (t_codex / "sqlite").mkdir(parents=True)

            state_src = codex._find_state_db(codex.DEFAULT_DATA_DIR)
            assert state_src is not None
            _copy_sqlite(state_src, t_codex / state_src.name)
            _copy_sqlite(codex.DEFAULT_DATA_DIR / ".codex-global-state.sqlite", t_codex / ".codex-global-state.sqlite")
            _copy_sqlite(codex.DEFAULT_DATA_DIR / "sqlite" / "codex.db", t_codex / "sqlite" / "codex.db")
            shutil.copy2(codex.DEFAULT_DATA_DIR / "config.toml", t_codex / "config.toml")

            # Copy source rollout files (.jsonl.zst) into isolated dir & rewrite rollout_path in temp DB
            u_list, sub_list = codex.list_sessions(src_proj, LIVE_SRC)
            self.assertGreater(len(u_list), 0)
            s_conn = sqlite3.connect(str(t_codex / state_src.name))
            copied_rollouts = []
            for s in u_list + sub_list:
                rf = codex._locate_rollout_file(codex.DEFAULT_DATA_DIR, s.extra["rollout_path"])
                if rf:
                    rel = rf.relative_to(codex.DEFAULT_DATA_DIR)
                    dst_rf = t_codex / rel
                    dst_rf.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(rf, dst_rf)
                    # Point temp state_5 rollout_path to temp copy (without .zst, matching real Codex!)
                    rp_no_zst = str(dst_rf)[:-4] if dst_rf.suffix == ".zst" else str(dst_rf)
                    s_conn.execute("UPDATE threads SET rollout_path=? WHERE id=?", (rp_no_zst, s.id))
                    copied_rollouts.append(dst_rf)
            s_conn.commit()
            s_conn.close()

            # Without create_target: should warn when target doesn't exist
            plan_no_create = codex.build_plan(
                LIVE_SRC, LIVE_DST, mode="merge", create_target=False, data_dir=t_codex
            )
            if codex.find_project_by_path(LIVE_DST, t_codex) is None:
                self.assertTrue(any("--create-target" in w for w in plan_no_create.warnings))

            # With create_target=True: full merge
            plan = codex.build_plan(
                LIVE_SRC, LIVE_DST, mode="merge", create_target=True, data_dir=t_codex
            )
            self.assertEqual(len(plan.sessions), len(u_list))
            self.assertEqual(len(plan.subagent_sessions), len(sub_list))

            bm = BackupManager("test_codex", backup_root=t_bak)
            bm.start(["codex"], {"test": True})
            res = codex.apply_plan(plan, bm, data_dir=t_codex)
            self.assertTrue(res.ok)

            # Verify state_5.sqlite
            s_conn = sqlite3.connect(str(t_codex / state_src.name))
            self.assertIsNone(
                s_conn.execute("SELECT id FROM projects WHERE id=?", (src_proj.extra["app_server_id"],)).fetchone()
            )
            for s in u_list + sub_list:
                cwd, sp = s_conn.execute("SELECT cwd, sandbox_policy FROM threads WHERE id=?", (s.id,)).fetchone()
                self.assertEqual(cwd, to_win_extended_path(LIVE_DST))
                self.assertIn(LIVE_DST.replace("\\", "\\\\"), sp)
            s_conn.close()

            # Verify .codex-global-state.sqlite
            g_conn = sqlite3.connect(str(t_codex / ".codex-global-state.sqlite"))
            g, _, _ = codex._read_global_settings(g_conn)
            g_conn.close()
            self.assertNotIn(src_proj.id, g["local-projects"])
            dst_proj_new = codex.find_project_by_path(LIVE_DST, t_codex)
            self.assertIsNotNone(dst_proj_new)
            for s in u_list:
                self.assertEqual(g["thread-project-assignments"][s.id]["projectId"], dst_proj_new.id)

            # Verify sqlite/codex.db local_thread_catalog
            c_conn = sqlite3.connect(str(t_codex / "sqlite" / "codex.db"))
            for s in u_list:
                row = c_conn.execute(
                    "SELECT cwd FROM local_thread_catalog WHERE thread_id=? AND host_id='local'", (s.id,)
                ).fetchone()
                if row:
                    self.assertEqual(row[0], LIVE_DST)
            c_conn.close()

            # Verify rollout .jsonl.zst was cleanly patched
            if copied_rollouts:
                raw_z = copied_rollouts[0].read_bytes()
                dec = codex._zstd_decompress(raw_z)
                self.assertIsNotNone(dec)
                first_line = json.loads(dec.decode("utf-8").splitlines()[0])
                self.assertEqual(first_line["payload"]["cwd"], LIVE_DST)

            # Verify config.toml trust entry added
            cfg_txt = (t_codex / "config.toml").read_text(encoding="utf-8")
            self.assertIn(f"[projects.'{LIVE_DST}']", cfg_txt)

            # Verify rollback
            self.assertTrue(BackupManager.restore(bm.snapshot_dir, skip_process_check=True))
            self.assertIsNotNone(codex.find_project_by_path(LIVE_SRC, t_codex))


class WorkBuddyIsolatedTests(unittest.TestCase):
    def test_merge_and_pick_with_file_moves_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hm_wb_test_") as td:
            tmp = Path(td)
            t_wb = tmp / ".workbuddy"
            t_bak = tmp / "backups"
            (t_wb / "projects" / "c-work-src").mkdir(parents=True)
            (t_wb / "projects" / "d-work-dst").mkdir(parents=True)
            (t_wb / "space-history" / "conversations").mkdir(parents=True)
            (t_wb / "user-123").mkdir(parents=True)

            # Create minimal realistic workbuddy.db
            conn = sqlite3.connect(str(t_wb / "workbuddy.db"))
            conn.executescript(
                """
                CREATE TABLE spaces (
                    id TEXT PRIMARY KEY, user_id TEXT, device_id TEXT, name TEXT,
                    primary_folder_path TEXT, create_folder_path TEXT, pinned INTEGER,
                    sort_order INTEGER, status TEXT, transport TEXT, deleted_at INTEGER,
                    created_at INTEGER, updated_at INTEGER, last_activity_at INTEGER
                );
                CREATE TABLE space_folders (
                    space_id TEXT, path TEXT, sort_order INTEGER, type TEXT,
                    PRIMARY KEY (space_id, path)
                );
                CREATE TABLE sessions (
                    id TEXT PRIMARY KEY, cwd TEXT, user_id TEXT, title TEXT, custom_title TEXT,
                    created_at INTEGER, updated_at INTEGER, deleted_at INTEGER, space_id TEXT
                );
                CREATE TABLE workspaces (path TEXT PRIMARY KEY, last_opened_at INTEGER);
                """
            )
            conn.execute(
                "INSERT INTO spaces VALUES ('sp-src','u1','d1','src','C:\\work\\src','C:\\work\\src',0,1,'active','local',-1,1000,1000,1000)"
            )
            conn.execute(
                "INSERT INTO spaces VALUES ('sp-dst','u1','d1','dst','D:\\work\\dst','D:\\work\\dst',0,2,'active','local',-1,1000,1000,1000)"
            )
            conn.execute("INSERT INTO space_folders VALUES ('sp-src','C:\\work\\src',0,'local')")
            conn.execute("INSERT INTO space_folders VALUES ('sp-dst','D:\\work\\dst',0,'local')")
            conn.execute(
                "INSERT INTO sessions VALUES ('sid-1','C:/work/src','u1','First',NULL,1000,1500,NULL,'sp-src')"
            )
            conn.execute(
                "INSERT INTO sessions VALUES ('sid-2','C:/work/src','u1','Second',NULL,2000,2500,NULL,'sp-src')"
            )
            conn.commit()
            conn.close()

            # Create session files & sidebar cache
            (t_wb / "projects" / "c-work-src" / "sid-1.jsonl").write_text('{"id":"1"}\n', encoding="utf-8")
            (t_wb / "projects" / "c-work-src" / "sid-1.acp-session.json").write_text("{}", encoding="utf-8")
            (t_wb / "projects" / "c-work-src" / "sid-2.jsonl").write_text('{"id":"2"}\n', encoding="utf-8")
            (t_wb / "user-123" / "sidebar-list-snapshot.json").write_text('{"items":[]}', encoding="utf-8")

            # Test pick mode (move only sid-1)
            plan_pick = wb.build_plan(
                r"C:\work\src", r"D:\work\dst", mode="pick", selected_ids={"sid-1"}, data_dir=t_wb
            )
            bm = BackupManager("test_wb_pick", backup_root=t_bak)
            bm.start([], {"test": True})
            res = wb.apply_plan(plan_pick, bm, data_dir=t_wb)
            self.assertTrue(res.ok)
            self.assertTrue((t_wb / "projects" / "d-work-dst" / "sid-1.jsonl").is_file())
            self.assertTrue((t_wb / "projects" / "d-work-dst" / "sid-1.acp-session.json").is_file())
            self.assertTrue((t_wb / "projects" / "c-work-src" / "sid-2.jsonl").is_file())
            self.assertFalse((t_wb / "user-123" / "sidebar-list-snapshot.json").exists())

            conn = sqlite3.connect(str(t_wb / "workbuddy.db"))
            self.assertEqual(
                conn.execute("SELECT space_id, cwd FROM sessions WHERE id='sid-1'").fetchone(),
                ("sp-dst", "D:/work/dst"),
            )
            self.assertEqual(
                conn.execute("SELECT space_id, cwd FROM sessions WHERE id='sid-2'").fetchone(),
                ("sp-src", "C:/work/src"),
            )
            # Source space must still be active in pick mode!
            self.assertEqual(conn.execute("SELECT deleted_at FROM spaces WHERE id='sp-src'").fetchone()[0], -1)
            conn.close()

            # Rollback pick
            self.assertTrue(BackupManager.restore(bm.snapshot_dir, skip_process_check=True))
            self.assertTrue((t_wb / "projects" / "c-work-src" / "sid-1.jsonl").is_file())
            self.assertFalse((t_wb / "projects" / "d-work-dst" / "sid-1.jsonl").exists())
            self.assertTrue((t_wb / "user-123" / "sidebar-list-snapshot.json").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
