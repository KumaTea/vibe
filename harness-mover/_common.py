"""Shared data models, path helpers, process monitor, backup/rollback manager,
and interactive session picker for harness-mover (pure Python standard library).
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlparse

BACKUP_ROOT = Path.home() / ".harness-mover-backups"

# Strip invisible bidi / BOM chars often pasted from Windows Explorer.
INVISIBLE_RE = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")


# ---------------------------------------------------------------- Data Models

@dataclass
class ProjectInfo:
    harness: str            # "codex" | "agy" | "wb"
    id: str                 # primary identifier (e.g. legacy_id for codex, uuid for agy/wb)
    name: str
    paths: list[str]        # canonical display paths (Windows backslash format on Win)
    session_count: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def primary_path(self) -> str:
        return self.paths[0] if self.paths else ""


@dataclass
class SessionInfo:
    harness: str
    id: str
    title: str
    created_at: float | None = None   # Unix seconds (UTC)
    updated_at: float | None = None   # Unix seconds (UTC)
    project_id: str = ""
    cwd: str = ""
    is_subagent: bool = False
    parent_id: str = ""
    subagent_ids: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def display_title(self, limit: int = 56) -> str:
        t = " ".join((self.title or "").split()) or "(无标题)"
        if limit and len(t) > limit:
            return t[: limit - 1] + "…"
        return t

    def created_str(self) -> str:
        if not self.created_at:
            return "----/--/-- --:--"
        dt = datetime.fromtimestamp(self.created_at, tz=timezone.utc).astimezone()
        return dt.strftime("%Y-%m-%d %H:%M")


@dataclass
class MigrationPlan:
    harness: str
    mode: str                         # "merge" | "pick"
    src_project: ProjectInfo | None
    dst_project: ProjectInfo | None
    target_cwd: str                   # canonical Windows path of target root
    sessions: list[SessionInfo] = field(default_factory=list)
    subagent_sessions: list[SessionInfo] = field(default_factory=list)
    create_target: bool = False
    target_name: str = ""             # custom name when create_target=True (default: leaf folder name)
    needs_target_creation: bool = False  # True when source has work but dst_project is missing
    actions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    files_to_backup: list[Path] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def total_sessions(self) -> int:
        return len(self.sessions) + len(self.subagent_sessions)

    @property
    def has_work(self) -> bool:
        return bool(self.sessions or self.subagent_sessions or (self.mode == "merge" and self.src_project))


@dataclass
class MigrationResult:
    harness: str
    ok: bool
    moved_sessions: int = 0
    moved_subagents: int = 0
    details: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str = ""


# ---------------------------------------------------------------- Path Helpers

def clean_input_path(raw: str) -> str:
    return INVISIBLE_RE.sub("", (raw or "").strip()).strip('"').strip("'")


def strip_win_prefix(p: str) -> str:
    if p.startswith("\\\\?\\UNC\\"):
        return "\\\\" + p[8:]
    if p.startswith("\\\\?\\"):
        return p[4:]
    return p


def norm_path(p: Path | str | None) -> str:
    """Case/separator-tolerant canonical key for path comparisons."""
    s = strip_win_prefix(clean_input_path(str(p or "")))
    if not s:
        return ""
    is_win = os.name == "nt" or bool(re.match(r"^[A-Za-z]:[\\/]", s)) or s.startswith("\\\\")
    if is_win:
        s = s.replace("/", "\\")
        if re.fullmatch(r"[A-Za-z]:\\+", s):
            return s[:2].lower() + "\\"
        return s.rstrip("\\").lower()
    return s.replace("\\", "/").rstrip("/") or "/"


def to_win_path(p: Path | str) -> str:
    """Canonical Windows display path with uppercase drive letter and backslashes."""
    s = strip_win_prefix(os.path.abspath(clean_input_path(str(p))))
    s = s.replace("/", "\\")
    if len(s) >= 2 and s[1] == ":":
        s = s[0].upper() + s[1:]
    if not re.fullmatch(r"[A-Za-z]:\\+", s):
        s = s.rstrip("\\")
    return s


def to_win_extended_path(win_path: str) -> str:
    """Convert 'D:\\GitHub\\vibe' -> '\\\\?\\D:\\GitHub\\vibe' (Codex state_5 style)."""
    p = to_win_path(win_path)
    if p.startswith("\\\\"):
        return "\\\\?\\UNC\\" + p[2:]
    return "\\\\?\\" + p


def to_posix_path(win_path: str) -> str:
    """Convert 'D:\\GitHub\\vibe' -> 'D:/GitHub/vibe' (WorkBuddy sessions.cwd style)."""
    return to_win_path(win_path).replace("\\", "/")


def to_file_uri_encoded(win_path: str) -> str:
    """Convert 'D:\\GitHub\\vibe' -> 'file:///d%3A/GitHub/vibe' (Antigravity encoded URI)."""
    p = to_win_path(win_path)
    if p.startswith("\\\\"):
        # UNC: \\host\share\path -> file://host/share/path
        rest = p[2:].replace("\\", "/")
        parts = rest.split("/", 1)
        host = parts[0]
        tail = "/" + quote(parts[1], safe="/") if len(parts) > 1 else ""
        return f"file://{host}{tail}"
    drive = p[0].lower()
    rest = p[2:].replace("\\", "/")
    return f"file:///{drive}%3A{quote(rest, safe='/')}"


def to_file_uri_unencoded(win_path: str) -> str:
    """Convert 'D:\\GitHub\\vibe' -> 'file:///d:/GitHub/vibe' (Antigravity f1/f9 URI)."""
    p = to_win_path(win_path)
    if p.startswith("\\\\"):
        rest = p[2:].replace("\\", "/")
        return f"file://{rest}"
    drive = p[0].lower()
    rest = p[2:].replace("\\", "/")
    return f"file:///{drive}:{rest}"


def decode_file_uri(uri: str) -> str:
    """Convert Antigravity file:/// URI back to Windows path."""
    u = unquote(uri or "").strip()
    if u.lower().startswith("file://"):
        parsed = urlparse(u)
        if parsed.netloc and parsed.netloc.lower() != "localhost":
            p = f"//{parsed.netloc}{parsed.path}"
        else:
            p = parsed.path or u[7:]
    else:
        p = u
    if re.match(r"^/[A-Za-z]:", p):
        p = p[1:]
    if len(p) >= 2 and p[1] == ":":
        p = p[0].upper() + p[1:]
    return p.replace("/", "\\").rstrip("\\")


def path_variants(path_str: str) -> set[str]:
    """Return normalized variants (abspath + realpath) for mapped-drive/symlink tolerance."""
    p = to_win_path(path_str)
    out = {norm_path(p)}
    try:
        rp = strip_win_prefix(os.path.realpath(p))
        if rp:
            out.add(norm_path(rp))
    except OSError:
        pass
    return {x for x in out if x}


def wb_cwd_to_slug(cwd: str, projects_dir: Path | None = None) -> str:
    """Convert WorkBuddy cwd ('D:/GitHub/vibe') -> 'd-GitHub-vibe' (reusing existing dir case if present)."""
    posix = to_posix_path(cwd)
    # Drive letter lowercase by default, matching c-AI-proj-chat / d-Data-vibe-chat
    if len(posix) >= 2 and posix[1] == ":":
        raw = posix[0].lower() + "-" + posix[3:]
    elif posix.startswith("//"):
        raw = posix[2:]
    else:
        raw = posix
    slug = re.sub(r"[/\\:]", "-", raw).strip("-")
    if projects_dir and projects_dir.is_dir():
        slug_lower = slug.lower()
        for entry in projects_dir.iterdir():
            if entry.is_dir() and entry.name.lower() == slug_lower:
                return entry.name
    return slug


def parse_iso_ts(val: str | int | float | None) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        v = float(val)
        return v / 1000.0 if v > 1e12 else v
    s = str(val).strip()
    if not s:
        return None
    try:
        # Handle 7-digit fractional seconds from Go/Rust RFC3339 timestamps
        s2 = re.sub(r"(\.\d{6})\d+", r"\1", s.replace("Z", "+00:00"))
        dt = datetime.fromisoformat(s2)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def open_sqlite_ro(path: Path) -> sqlite3.Connection:
    uri = "file:" + path.as_posix().replace("?", "%3f").replace("#", "%23")
    for suffix in ("?mode=ro", "?mode=ro&immutable=1"):
        try:
            conn = sqlite3.connect(uri + suffix, uri=True, timeout=3.0)
            conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            return conn
        except sqlite3.Error:
            pass
    raise sqlite3.OperationalError(f"Cannot open SQLite read-only: {path}")


def checkpoint_and_close(conn: sqlite3.Connection) -> None:
    """Flush WAL changes cleanly before closing a writable SQLite connection."""
    try:
        conn.commit()
        mode = conn.execute("PRAGMA journal_mode").fetchone()
        if mode and str(mode[0]).lower() == "wal":
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.Error:
        pass
    finally:
        conn.close()


# ---------------------------------------------------------------- Process Monitor (Win32 ctypes)

@dataclass
class RunningProcess:
    pid: int
    name: str
    exe_path: str


def _list_windows_processes() -> list[RunningProcess]:
    """Fast (<15ms), zero-subprocess Win32 process enumeration via CreateToolhelp32Snapshot."""
    if os.name != "nt":
        return []

    TH32CS_SNAPPROCESS = 0x00000002
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.restype = wintypes.BOOL
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32NextW.restype = wintypes.BOOL
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    k32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE or not snap:
        return []

    procs: list[RunningProcess] = []
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not k32.Process32FirstW(snap, ctypes.byref(pe)):
            return []
        buf = ctypes.create_unicode_buffer(1024)
        while True:
            pid = int(pe.th32ProcessID)
            name = pe.szExeFile
            exe_path = ""
            h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if h:
                try:
                    size = wintypes.DWORD(len(buf))
                    if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                        exe_path = buf.value
                finally:
                    k32.CloseHandle(h)
            procs.append(RunningProcess(pid=pid, name=name, exe_path=exe_path))
            if not k32.Process32NextW(snap, ctypes.byref(pe)):
                break
    finally:
        k32.CloseHandle(snap)
    return procs


def detect_running_harness_processes(harnesses: list[str]) -> dict[str, list[RunningProcess]]:
    """Return {harness: [RunningProcess, ...]} for DB-owning processes that must exit before writing.

    Explicitly excludes persistent OS/Chrome helpers that do NOT hold DB locks:
    - codex-windows-sandbox-service.exe (Windows system service)
    - extension-host.exe / browser-extension-native-host.exe (Chrome native messaging hosts)
    """
    all_procs = _list_windows_processes()
    wanted = set(harnesses)
    found: dict[str, list[RunningProcess]] = {h: [] for h in harnesses}

    for p in all_procs:
        nl = p.name.lower()
        pl = p.exe_path.lower()

        if "codex" in wanted:
            if nl in ("codex-windows-sandbox-service.exe", "extension-host.exe"):
                pass
            elif nl in ("codex.exe", "codex-app-server.exe", "codex-code-mode-host.exe"):
                found["codex"].append(p)
            elif nl == "chatgpt.exe" and ("codex" in pl or "openai" in pl or not pl):
                found["codex"].append(p)

        if "agy" in wanted:
            if nl == "antigravity.exe":
                found["agy"].append(p)
            elif nl.startswith("language_server") and ("antigravity" in pl or ".gemini" in pl):
                found["agy"].append(p)

        if "wb" in wanted:
            if nl == "browser-extension-native-host.exe":
                pass
            elif nl in ("workbuddy.exe", "codebuddy.exe"):
                found["wb"].append(p)
            elif ("\\workbuddy\\" in pl or "\\.workbuddy\\" in pl) and nl not in (
                "browser-extension-native-host.exe",
            ):
                found["wb"].append(p)

    return {h: lst for h, lst in found.items() if lst}


HARNESS_DISPLAY = {
    "codex": "Codex (ChatGPT Desktop / CLI)",
    "agy": "Antigravity",
    "wb": "WorkBuddy",
}


def wait_for_harnesses_exit(
    harnesses: list[str],
    *,
    poll_interval: float = 1.5,
    settle_seconds: float = 1.2,
    no_wait: bool = False,
) -> bool:
    """Check if any target harness is running; if so, prompt user to exit and wait until all exit.

    Returns True when safe to proceed, False if blocked (`no_wait=True`) or user interrupted.
    """
    active = detect_running_harness_processes(harnesses)
    if not active:
        return True

    def _summarize(act: dict[str, list[RunningProcess]]) -> str:
        parts = []
        for h, plist in act.items():
            by_name: dict[str, int] = {}
            for p in plist:
                by_name[p.name] = by_name.get(p.name, 0) + 1
            detail = ", ".join(f"{k}×{v}" for k, v in sorted(by_name.items()))
            parts.append(f"  - {HARNESS_DISPLAY.get(h, h)}: {detail}")
        return "\n".join(parts)

    print("\n[!] 检测到以下待迁移的 Harness 正在运行（为避免 SQLite WAL 损坏或内存回写覆盖，写入前必须退出）：")
    print(_summarize(active))

    if no_wait:
        print("\n[中止] 已指定 --no-wait，请先手动完全退出上述客户端后重试。")
        return False

    print("\n请完全退出上述客户端（注意检查右下角系统托盘），正在自动等待退出...（按 Ctrl+C 取消）")
    last_sig = _summarize(active)
    try:
        while active:
            time.sleep(poll_interval)
            active = detect_running_harness_processes(harnesses)
            if not active:
                break
            sig = _summarize(active)
            if sig != last_sig:
                print("\n[等待中] 仍有以下进程未退出：")
                print(sig)
                last_sig = sig
        print(f"[OK] 所有目标 Harness 已退出，等待 {settle_seconds:.1f}s 确保 WAL 落盘完成...")
        time.sleep(settle_seconds)
        # Double-check nothing respawned during settle window
        again = detect_running_harness_processes(harnesses)
        if again:
            return wait_for_harnesses_exit(
                harnesses, poll_interval=poll_interval, settle_seconds=settle_seconds, no_wait=no_wait
            )
        return True
    except KeyboardInterrupt:
        print("\n[已取消] 未对任何数据库进行修改。")
        return False


# ---------------------------------------------------------------- Backup & Rollback

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class BackupManager:
    """Snapshot every touched file (including SQLite -wal/-shm) before apply, with exact rollback."""

    def __init__(self, label: str, backup_root: Path = BACKUP_ROOT) -> None:
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        safe_label = re.sub(r"[^A-Za-z0-9._-]+", "_", label).strip("_")[:48] or "migration"
        self.snapshot_dir = backup_root / f"{ts}-{safe_label}"
        self.files_dir = self.snapshot_dir / "files"
        self.manifest_path = self.snapshot_dir / "manifest.json"
        self._backed_up: dict[str, dict[str, Any]] = {}
        self._moved_entries: list[dict[str, str]] = []
        self._created_paths: list[str] = []
        self._harnesses: list[str] = []
        self._meta: dict[str, Any] = {}

    def start(self, harnesses: list[str], meta: dict[str, Any]) -> None:
        self._harnesses = list(harnesses)
        self._meta = dict(meta)
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self._write_manifest()

    def backup_file(self, path: Path) -> None:
        """Back up a file (and its -wal / -shm siblings if SQLite). Safe to call multiple times."""
        targets = [path]
        if path.suffix.lower() in (".sqlite", ".db"):
            targets.append(Path(str(path) + "-wal"))
            targets.append(Path(str(path) + "-shm"))

        for p in targets:
            key = norm_path(p)
            if key in self._backed_up:
                continue
            if p.is_file():
                rel_name = f"{len(self._backed_up):04d}_{p.name}"
                dest = self.files_dir / rel_name
                shutil.copy2(p, dest)
                self._backed_up[key] = {
                    "original": str(p),
                    "backup": rel_name,
                    "existed": True,
                    "sha256": _sha256(dest),
                }
            else:
                self._backed_up[key] = {
                    "original": str(p),
                    "backup": None,
                    "existed": False,
                }
        self._write_manifest()

    def record_created(self, path: Path) -> None:
        s = str(path)
        if s not in self._created_paths:
            self._created_paths.append(s)
            self._write_manifest()

    def record_move(self, src: Path, dst: Path) -> None:
        self._moved_entries.append({"src": str(src), "dst": str(dst)})
        self._write_manifest()

    def _write_manifest(self) -> None:
        payload = {
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "harnesses": self._harnesses,
            "meta": self._meta,
            "files": list(self._backed_up.values()),
            "created": self._created_paths,
            "moves": self._moved_entries,
        }
        tmp = self.manifest_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.manifest_path)

    @staticmethod
    def list_snapshots(backup_root: Path = BACKUP_ROOT) -> list[Path]:
        if not backup_root.is_dir():
            return []
        snaps = [
            p for p in backup_root.iterdir()
            if p.is_dir() and (p / "manifest.json").is_file()
        ]
        return sorted(snaps, reverse=True)

    @staticmethod
    def restore(
        snapshot_dir: Path,
        *,
        no_wait: bool = False,
        skip_process_check: bool = False,
    ) -> bool:
        manifest_p = snapshot_dir / "manifest.json"
        if not manifest_p.is_file():
            raise FileNotFoundError(f"找不到快照清单：{manifest_p}")
        data = json.loads(manifest_p.read_text(encoding="utf-8"))
        harnesses = data.get("harnesses")
        if harnesses is None:
            harnesses = ["codex", "agy", "wb"]
        if not skip_process_check and harnesses and not wait_for_harnesses_exit(harnesses, no_wait=no_wait):
            return False

        # 1. Reverse directory/file moves (in reverse order)
        for mv in reversed(data.get("moves", [])):
            src = Path(mv["src"])
            dst = Path(mv["dst"])
            if dst.exists() and not src.exists():
                src.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(dst), str(src))

        # 2. Delete newly created files
        for created_s in reversed(data.get("created", [])):
            cp = Path(created_s)
            if cp.is_file():
                cp.unlink()

        # 3. Restore backed-up files (or remove files that didn't exist before)
        files_dir = snapshot_dir / "files"
        for item in data.get("files", []):
            orig = Path(item["original"])
            if item.get("existed"):
                bak = files_dir / item["backup"]
                if not bak.is_file():
                    raise FileNotFoundError(f"备份文件缺失：{bak}")
                orig.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(bak, orig)
            else:
                if orig.is_file():
                    orig.unlink()
        return True


# ---------------------------------------------------------------- Interactive Picker

def _parse_selection_expr(expr: str, max_idx: int) -> set[int] | None:
    """Parse expressions like '1', '1,3,5', '2-4', '1-3,6' into 1-based indices."""
    selected: set[int] = set()
    for part in re.split(r"[\s,]+", expr.strip()):
        if not part:
            continue
        if "-" in part:
            m = re.fullmatch(r"(\d+)-(\d+)", part)
            if not m:
                return None
            a, b = int(m.group(1)), int(m.group(2))
            if a < 1 or b > max_idx or a > b:
                return None
            selected.update(range(a, b + 1))
        elif part.isdigit():
            v = int(part)
            if v < 1 or v > max_idx:
                return None
            selected.add(v)
        else:
            return None
    return selected


def select_sessions_interactive(
    sessions: list[SessionInfo],
    src_label: str,
    dst_label: str,
) -> list[SessionInfo] | None:
    """Interactive multi-session picker sorted chronologically (creation order).

    Returns selected SessionInfo list, or None if cancelled.
    """
    if not sessions:
        print(f"未在 {src_label} 中找到可迁移的会话。")
        return []

    ordered = sorted(sessions, key=lambda s: (s.created_at or 0.0, s.harness, s.id))
    selected_idx: set[int] = set()  # 1-based indices in `ordered`
    keyword = ""

    def _visible_indices() -> list[int]:
        if not keyword:
            return list(range(1, len(ordered) + 1))
        kw = keyword.lower()
        return [
            i for i, s in enumerate(ordered, 1)
            if kw in (s.title or "").lower()
            or kw in s.id.lower()
            or kw in s.harness.lower()
        ]

    while True:
        vis = _visible_indices()
        print("\n" + "=" * 78)
        print(f"选择要从 [{src_label}] 迁移到 [{dst_label}] 的会话（按创建时间升序）")
        if keyword:
            print(f"当前过滤关键字: {keyword!r}（显示 {len(vis)}/{len(ordered)} 条，输入 'c' 清除过滤）")
        print("-" * 78)
        for i in vis:
            s = ordered[i - 1]
            mark = "x" if i in selected_idx else " "
            sub_tag = f" (+{len(s.subagent_ids)}子)" if s.subagent_ids else ""
            print(
                f" [{mark}] {i:>2}. [{s.harness:<5}] {s.created_str()} | "
                f"{s.display_title(42):<42} | {s.id[:8]}{sub_tag}"
            )
        print("-" * 78)
        print(f"已选 {len(selected_idx)}/{len(ordered)} 条")
        print("指令：编号/范围切换选中(如 1,3-5) | a 全选当前 | n 清空 | /词 过滤 | c 清过滤 | ok 确认 | q 取消")
        try:
            cmd = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n[已取消]")
            return None

        low = cmd.lower()
        if low in ("q", "quit", "exit"):
            return None
        if low in ("ok", "go", "done", "y", "yes", ""):
            if not selected_idx:
                print("尚未选中任何会话；输入编号选择，或输入 q 取消。")
                continue
            return [ordered[i - 1] for i in sorted(selected_idx)]
        if low in ("a", "all"):
            selected_idx.update(vis)
            continue
        if low in ("n", "none"):
            selected_idx.clear()
            continue
        if low == "c":
            keyword = ""
            continue
        if cmd.startswith("/") or low.startswith("s "):
            keyword = cmd[1:].strip() if cmd.startswith("/") else cmd[2:].strip()
            continue

        parsed = _parse_selection_expr(cmd, len(ordered))
        if parsed is None:
            print(f"无法识别的输入：{cmd!r}（示例：1 或 1,3-5 或 /关键词 或 ok）")
            continue
        for idx in parsed:
            if idx in selected_idx:
                selected_idx.remove(idx)
            else:
                selected_idx.add(idx)
