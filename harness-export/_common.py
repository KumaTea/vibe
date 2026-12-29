"""Shared utilities, data model, CLI helpers, and Markdown/split-folder renderer
for chat history exporters (pure standard library).
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

try:
    from compression import zstd as _stdlib_zstd  # Python 3.14+ (PEP 784)
except ImportError:
    _stdlib_zstd = None

_ZSTD_WARNED = False

# Strip invisible bidi / BOM characters often copied from Windows Explorer.
INVISIBLE_RE = re.compile("[\u200e\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_LOCAL_MIN = datetime(1970, 1, 1, tzinfo=timezone.utc).astimezone()


# ---------------------------------------------------------------- Data model

@dataclass
class Event:
    kind: str  # user | assistant | thinking | tool_use | tool_result | system | injected
    ts: datetime | None = None
    text: str = ""
    model: str = ""
    name: str = ""   # tool name or injected sender/status label
    args: Any = None  # raw tool arguments (dict/list/str)
    meta: str = ""   # extra heading suffix (e.g. toolSummary, "失败", injected kind/summary)


@dataclass
class Session:
    id: str
    title: str = ""
    original_title: str = ""
    created: datetime | None = None
    updated: datetime | None = None
    workspaces: list[str] = field(default_factory=list)
    model: str = ""
    events: list[Event] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    subagents: list[Session] = field(default_factory=list)
    list_tag: str = ""
    source: str = ""

    def counts(self) -> tuple[int, int, int]:
        u = sum(1 for e in self.events if e.kind == "user" and e.text.strip())
        a = sum(1 for e in self.events if e.kind == "assistant" and e.text.strip())
        t = sum(1 for e in self.events if e.kind == "tool_use")
        return u, a, t

    def display_title(self, limit: int = 0) -> str:
        t = (self.title or "").strip()
        if not t:
            for e in self.events:
                if e.kind == "user" and e.text.strip():
                    t = e.text.strip().splitlines()[0][:60]
                    break
        if not t:
            for e in self.events:
                if e.kind == "injected" and (e.meta or e.text.strip()):
                    t = (e.text.strip().splitlines()[0] if e.text.strip() else e.meta)[:60]
                    break
        t = t or "(无标题)"
        if limit and len(t) > limit:
            return t[:limit] + "…"
        return t

    def distinct_original_title(self) -> str:
        orig = (self.original_title or "").strip()
        if orig and orig != self.display_title():
            return orig
        return ""


# ---------------------------------------------------------------- Path & IO helpers

def strip_win_prefix(p: str) -> str:
    """Remove Windows extended-length path prefixes (\\\\?\\UNC\\ or \\\\?\\)."""
    if p.startswith("\\\\?\\UNC\\"):
        return "\\\\" + p[8:]
    if p.startswith("\\\\?\\"):
        return p[4:]
    return p


def norm_path(p: Path | str | None) -> str:
    """Normalize a path for case/separator-tolerant comparison (preserves UNC \\\\)."""
    s = strip_win_prefix(str(p or "").strip())
    if not s:
        return ""
    is_win = os.name == "nt" or bool(re.match(r"^[A-Za-z]:[\\/]", s)) or s.startswith("\\\\")
    if is_win:
        s = s.replace("/", "\\")
        # Keep root backslash for drive roots ("c:\") or bare UNC prefix
        if re.fullmatch(r"[A-Za-z]:\\+", s):
            return s[:2].lower() + "\\"
        return s.rstrip("\\").lower()
    s = s.replace("\\", "/").rstrip("/")
    return s or "/"


def path_sep(normed: str) -> str:
    if os.name == "nt" or normed.startswith("\\\\") or bool(re.match(r"^[a-z]:\\", normed)):
        return "\\"
    return "/"


def realpath_safe(p: Path | str) -> str:
    try:
        return strip_win_prefix(os.path.realpath(str(p)))
    except OSError:
        return ""


def target_path_variants(workspace: str | Path | None = None) -> tuple[Path, set[str], list[str]]:
    """Resolve target workspace into (abs_path, normalized_variants, raw_variants).

    Includes both abspath and realpath so Windows mapped network drives (e.g. Z:\\work\\proj)
    and their underlying UNC paths (\\\\fileserver\\share\\work\\proj) or symlinks both match.
    """
    raw_target = Path(workspace).expanduser() if workspace else Path.cwd()
    abs_str = strip_win_prefix(os.path.abspath(str(raw_target)))
    raws = [abs_str]
    real_str = realpath_safe(abs_str)
    if real_str and norm_path(real_str) != norm_path(abs_str):
        raws.append(real_str)
    norms = {norm_path(r) for r in raws if norm_path(r)}
    return Path(abs_str), norms, raws


def _match_norm(candidate: str, targets: set[str], include_subfolders: bool) -> bool:
    if not candidate:
        return False
    if candidate in targets:
        return True
    if include_subfolders:
        for t in targets:
            sep = path_sep(t)
            prefix = t if t.endswith(sep) else t + sep
            if candidate.startswith(prefix):
                return True
    return False


def matches_workspace(
    candidate: str | Path | None,
    targets: set[str],
    include_subfolders: bool = False,
    resolve_candidate: bool = True,
) -> bool:
    """Check whether candidate path matches target workspace norms (supports mapped drives/symlinks)."""
    if not candidate:
        return False
    nc = norm_path(candidate)
    if _match_norm(nc, targets, include_subfolders):
        return True
    if resolve_candidate:
        # Resolve drive-letter / symlink candidates (skip slow probes on offline UNC hosts)
        s = str(candidate)
        if not s.startswith("\\\\") or any(t.startswith("\\\\") for t in targets):
            rc = norm_path(realpath_safe(s))
            if rc and rc != nc and _match_norm(rc, targets, include_subfolders):
                return True
    return False


def _iter_text_lines(path: Path) -> Iterator[str]:
    """Yield decoded UTF-8 lines from plain, .gz, or .zst files."""
    global _ZSTD_WARNED
    suffix = path.suffix.lower()
    try:
        if suffix == ".zst":
            if _stdlib_zstd is not None:
                with _stdlib_zstd.open(path, "rt", encoding="utf-8", errors="replace") as fh:
                    yield from fh
                return
            try:
                import zstandard  # type: ignore[import-not-found]
                with path.open("rb") as raw_fh:
                    with zstandard.ZstdDecompressor().stream_reader(raw_fh) as reader:
                        with io.TextIOWrapper(reader, encoding="utf-8", errors="replace") as fh:
                            yield from fh
                return
            except ImportError:
                pass
            try:
                import pyzstd  # type: ignore[import-not-found]
                with pyzstd.open(path, "rt", encoding="utf-8", errors="replace") as fh:
                    yield from fh
                return
            except ImportError:
                pass
            zstd_exe = shutil.which("zstd")
            if zstd_exe:
                proc = subprocess.Popen(
                    [zstd_exe, "-dc", str(path)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
                assert proc.stdout is not None
                try:
                    with io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="replace") as fh:
                        yield from fh
                finally:
                    proc.wait()
                return
            if not _ZSTD_WARNED:
                _ZSTD_WARNED = True
                print(
                    f"警告：无法解压 {path.name}（需要 Python 3.14+ 标准库 compression.zstd，"
                    "或安装 zstandard / pyzstd / zstd CLI），已跳过 .zst 文件。",
                    file=sys.stderr,
                )
            return
        if suffix == ".gz":
            with gzip.open(path, "rt", encoding="utf-8", errors="replace") as fh:
                yield from fh
            return
        with path.open(encoding="utf-8", errors="replace") as fh:
            yield from fh
    except OSError:
        return


def read_jsonl(path: Path) -> Iterator[dict]:
    """Yield parsed JSON objects from a JSONL file (plain, .zst, or .gz), skipping malformed lines."""
    for line in _iter_text_lines(path):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            yield obj


def open_sqlite_ro(path: Path, prefix: str = "chatexport-") -> sqlite3.Connection:
    """Open SQLite read-only; if locked, copy db (+ -wal/-shm) to a temp dir and open that."""
    uri = "file:" + str(path).replace("\\", "/").replace("?", "%3f").replace("#", "%23")
    for suffix in ("?mode=ro", "?mode=ro&immutable=1"):
        try:
            conn = sqlite3.connect(uri + suffix, uri=True, timeout=5)
            conn.execute("select 1 from sqlite_master limit 1").fetchall()
            return conn
        except sqlite3.Error:
            pass
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    for extra in ("", "-wal", "-shm"):
        src = path.with_name(path.name + extra)
        if src.exists():
            try:
                shutil.copy2(src, tmp / src.name)
            except OSError:
                pass
    return sqlite3.connect(tmp / path.name, timeout=10)


# ---------------------------------------------------------------- Formatting helpers

def parse_ts(raw: Any) -> datetime | None:
    """Parse ISO-8601 string or epoch seconds/milliseconds into local timezone-aware datetime."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw.astimezone() if raw.tzinfo else raw.replace(tzinfo=timezone.utc).astimezone()
    if isinstance(raw, (int, float)):
        val = float(raw)
        if val <= 0:
            return None
        # Heuristic: > 1e11 is epoch milliseconds, otherwise epoch seconds
        if val > 1e11:
            val /= 1000.0
        try:
            return datetime.fromtimestamp(val, tz=timezone.utc).astimezone()
        except (ValueError, OSError, OverflowError):
            return None
    s = str(raw).strip()
    if not s:
        return None
    s = re.sub(r"(\.\d{6})\d+", r"\1", s)  # nanoseconds -> microseconds
    s = s.replace("Z", "+00:00").replace(" ", "T", 1)
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone()


def fmt_time(dt: datetime | None, with_date: bool = False) -> str:
    if not dt:
        return "?"
    return dt.strftime("%Y-%m-%d %H:%M:%S" if with_date else "%H:%M:%S")


def clip(text: str, limit: int) -> str:
    if limit and len(text) > limit:
        return text[:limit].rstrip() + f"\n…（已截断，原文 {len(text)} 字）"
    return text


def fence(text: str, lang: str = "") -> str:
    runs = [len(m) for m in re.findall(r"`+", text)]
    bar = "`" * max(3, (max(runs) + 1) if runs else 3)
    return f"{bar}{lang}\n{text}\n{bar}"


def pretty_json(raw: Any) -> str:
    if isinstance(raw, (dict, list)):
        return json.dumps(raw, ensure_ascii=False, indent=2)
    if isinstance(raw, str):
        try:
            return json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
        except ValueError:
            return raw
    return str(raw or "")


def sort_key(s: Session) -> tuple[datetime, str]:
    return (s.created or s.updated or _LOCAL_MIN, s.id)


# ---------------------------------------------------------------- CLI builder

def clean_argv() -> None:
    sys.argv = [INVISIBLE_RE.sub("", a) for a in sys.argv]


def build_parser(
    app_name: str,
    default_prefix: str,
    description: str,
    *,
    workspace_scoped: bool = True,
    has_system: bool = False,
    has_injected: bool = False,
    default_data_dir: Path | str | None = None,
) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=description,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="默认只输出用户与模型正文；加 --thinking / --tools（或 --full）附带细节。",
    )
    ap.add_argument(
        "-o", "--output", default=None,
        help=f"输出路径（单文件默认 {default_prefix}-export.md，用 - 输出到标准输出；配合 --split 时为输出目录）",
    )
    ap.add_argument(
        "--split", nargs="?", const="", default=None, metavar="DIR",
        help=f"按会话拆分导出到文件夹（每会话一个编号文件 + INDEX.md 索引），默认目录 {default_prefix}-export/",
    )
    ap.add_argument("-u", "--user-only", action="store_true", help="只导用户消息，不含模型回复")
    ap.add_argument("--thinking", action="store_true", help="包含模型深度思考")
    ap.add_argument("--tools", action="store_true", help="包含工具调用与工具结果")
    if has_system:
        ap.add_argument("--system", action="store_true", help="包含系统消息 / 环境上下文")
    if has_injected:
        ap.add_argument("--injected", action="store_true", help="包含自动注入的协作与任务通知消息")
    full_parts = ["--thinking", "--tools"]
    if has_system:
        full_parts.append("--system")
    if has_injected:
        full_parts.append("--injected")
    ap.add_argument("--full", action="store_true", help=f"= {' '.join(full_parts)}")
    if workspace_scoped:
        scope = ap.add_mutually_exclusive_group()
        scope.add_argument("--all", action="store_true", help="导出全部工作区的会话")
        scope.add_argument("-w", "--workspace", default=None, help="按工作区目录过滤（默认当前目录）")
        ap.add_argument("-r", "--include-subfolders", action="store_true", help="同时包含子目录对应的工作区")
    ap.add_argument("--session", default=None, help="只导 ID 前缀匹配的会话")
    ap.add_argument("--list", action="store_true", help="只列出会话摘要，不导出")
    if default_data_dir is not None:
        ap.add_argument("--data-dir", default=None, help=f"{app_name} 数据目录，默认 {default_data_dir}")
    ap.add_argument(
        "--tool-output-limit", type=int, default=800,
        help="工具参数/结果单条截断字数，0 表示不截断（默认 800）",
    )
    ap.add_argument(
        "--thinking-limit", type=int, default=4000,
        help="单条思考/系统消息截断字数，0 表示不截断（默认 4000）",
    )
    ap.add_argument("--no-model", action="store_true", help="消息标题里不显示模型名")
    return ap


def apply_full_flag(
    args: argparse.Namespace, *, has_system: bool = False, has_injected: bool = False
) -> None:
    if not hasattr(args, "system"):
        args.system = False
    if not hasattr(args, "injected"):
        args.injected = False
    if args.full:
        args.thinking = True
        args.tools = True
        if has_system:
            args.system = True
        if has_injected:
            args.injected = True


def mode_description(args: argparse.Namespace) -> str:
    if args.user_only:
        return "仅用户消息"
    extras = [
        label for label, on in (
            ("深度思考", args.thinking),
            ("工具调用", args.tools),
            ("协作/通知消息", getattr(args, "injected", False)),
            ("系统消息", getattr(args, "system", False)),
        ) if on
    ]
    return ("正文 + " + "、".join(extras)) if extras else "仅正文"


# ---------------------------------------------------------------- Rendering & output

def render_session(
    s: Session,
    args: argparse.Namespace,
    lines: list[str],
    *,
    level: int = 2,
    label: str = "",
    title_limit: int = 0,
    show_source: bool = False,
) -> None:
    h = "#" * level
    mh = "#" * (level + 1)
    u, a, t = s.counts()
    title = s.display_title(title_limit)
    prefix_parts = [p for p in (label, f"[{s.source}]" if show_source and s.source else "") if p]
    head = f"{' · '.join(prefix_parts)} · {title}" if prefix_parts else title

    lines.append(f"{h} {head}")
    lines.append("")
    if show_source and s.source:
        lines.append(f"- 工具: {s.source}")
    lines.append(f"- session: `{s.id}`")
    orig = s.distinct_original_title()
    if orig:
        lines.append(f"- 原始标题: {orig}")
    if s.workspaces:
        lines.append("- 工作区: " + ", ".join(f"`{w}`" for w in s.workspaces))
    if s.created and s.updated and s.updated != s.created:
        lines.append(f"- 时间: {fmt_time(s.created, True)} → {fmt_time(s.updated, True)}")
    else:
        lines.append(f"- 时间: {fmt_time(s.created or s.updated, True)}")
    if args.user_only:
        lines.append(f"- 消息: 用户 {u} 条（未包含模型回复）")
    else:
        stat = f"- 消息: 用户 {u} 条 / 模型 {a} 条"
        if t:
            stat += f" / 工具调用 {t} 次"
        lines.append(stat)
    if s.model:
        lines.append(f"- 模型: `{s.model}`")
    for note in s.notes:
        lines.append(f"- {note}")
    lines.append("")

    for ev in s.events:
        ts = fmt_time(ev.ts)
        kind = ev.kind
        if kind == "user":
            if ev.text.strip():
                lines.append(f"{mh} {ts} · 用户")
                lines.append("")
                lines.append(ev.text.strip())
                lines.append("")
        elif kind == "injected":
            if not getattr(args, "injected", False):
                continue
            head_txt = f"{ts} · {ev.meta}" if ev.meta else f"{ts} · {ev.name or '注入消息'}"
            lines.append(f"**{head_txt}**")
            lines.append("")
            lines.append(ev.text.strip() or "（空）")
            lines.append("")
        elif kind == "assistant":
            if args.user_only or not ev.text.strip():
                continue
            m = f" · {ev.model}" if ev.model and not args.no_model else ""
            lines.append(f"{mh} {ts} · 模型{m}")
            lines.append("")
            lines.append(ev.text.strip())
            lines.append("")
        elif kind == "thinking":
            if args.user_only or not args.thinking or not ev.text.strip():
                continue
            lines.append(f"**{ts} · 深度思考**")
            lines.append("")
            lines.append(clip(ev.text.strip(), args.thinking_limit))
            lines.append("")
        elif kind == "tool_use":
            if args.user_only or not args.tools:
                continue
            suffix = f" · {ev.meta}" if ev.meta else ""
            lines.append(f"**{ts} · 工具调用 `{ev.name or '?'}`{suffix}**")
            lines.append("")
            lines.append(fence(clip(pretty_json(ev.args), args.tool_output_limit), "json"))
            lines.append("")
        elif kind == "tool_result":
            if args.user_only or not args.tools:
                continue
            suffix = f" · {ev.meta}" if ev.meta else ""
            lines.append(f"**{ts} · 工具结果 `{ev.name or '输出'}`{suffix}**")
            lines.append("")
            lines.append(clip(ev.text.strip(), args.tool_output_limit) or "（空）")
            lines.append("")
        elif kind == "system":
            if args.user_only or not getattr(args, "system", False) or not ev.text.strip():
                continue
            lines.append(f"**{ts} · 系统消息**")
            lines.append("")
            lines.append(clip(ev.text.strip(), args.thinking_limit))
            lines.append("")

    for child in s.subagents:
        render_session(
            child, args, lines,
            level=min(level + 1, 5),
            label=f"子代理 {child.id[:13]}",
            title_limit=40,
        )


def _escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ").strip()


def _write_stdout(text: str) -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except BrokenPipeError:
        try:
            sys.stdout.close()
        finally:
            os._exit(0)


def _write_if_changed(path: Path, text: str) -> str:
    """Write UTF-8 text only when missing or bytes differ. Returns 'created' | 'updated' | 'skipped'."""
    data = text.encode("utf-8")
    try:
        st = path.stat()
    except OSError:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return "created"
    if st.st_size == len(data):
        try:
            if path.read_bytes() == data:
                return "skipped"
        except OSError:
            pass
    path.write_bytes(data)
    return "updated"


def output_sessions(
    app_name: str,
    default_prefix: str,
    scope_desc: str,
    sessions: list[Session],
    args: argparse.Namespace,
    *,
    show_source: bool = False,
) -> None:
    """Handle --list, single-file (-o), stdout (-o -), or split-folder (--split) output."""
    if not sessions:
        sys.exit("没有找到任何会话记录。")

    sessions.sort(key=sort_key)

    if args.list:
        for i, s in enumerate(sessions, 1):
            u, a, t = s.counts()
            tag = s.source if (show_source and s.source) else (s.list_tag or (s.workspaces[0] if s.workspaces else "-"))
            title_txt = s.display_title()
            orig = s.distinct_original_title()
            if orig:
                title_txt = f"{title_txt} (原: {orig})"
            print(
                f"{i:>3}. {s.id}  {fmt_time(s.created or s.updated, True)}  "
                f"{u:>3}u/{a:>3}a/{t:>3}t  [{tag}]  {title_txt}"
            )
        print(f"\n共 {len(sessions)} 个会话")
        return

    mode = mode_description(args)
    source_summary = ""
    if show_source:
        counts: dict[str, int] = {}
        for s in sessions:
            k = s.source or "未知"
            counts[k] = counts.get(k, 0) + 1
        source_summary = " [" + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) + "]"

    # Split-folder mode: one file per session + INDEX.md (skip unchanged files)
    if args.split is not None:
        if args.output == "-":
            sys.exit("错误：--split 不能与 -o - 同时使用。")
        dir_str = args.split or args.output or f"{default_prefix}-export"
        out_dir = Path(dir_str).expanduser()
        out_dir.mkdir(parents=True, exist_ok=True)

        width = max(3, len(str(len(sessions))))
        idx_lines = [
            f"# {app_name} 会话导出索引",
            "",
            f"- 范围: {scope_desc}",
            f"- 会话数: {len(sessions)}{source_summary}",
            f"- 模式: {mode}",
            "",
        ]
        has_orig = any(s.distinct_original_title() for s in sessions)
        headers = ["序号", "文件"]
        if show_source:
            headers.append("工具")
        headers += ["创建时间", "消息数", "Session ID", "标题"]
        if has_orig:
            headers.append("原始标题")
        idx_lines += [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join(["---"] * len(headers)) + " |",
        ]
        total_chars = 0
        stats = {"created": 0, "updated": 0, "skipped": 0}
        for i, s in enumerate(sessions, 1):
            fname = f"{i:0{width}d}.md"
            s_lines: list[str] = []
            render_session(s, args, s_lines, level=1, label=f"会话 {i}", show_source=show_source)
            content = "\n".join(s_lines).rstrip() + "\n"
            stats[_write_if_changed(out_dir / fname, content)] += 1
            total_chars += len(content)

            u, a, _ = s.counts()
            counts_str = f"{u}u" if args.user_only else f"{u}u / {a}a"
            row = [str(i), f"[{fname}]({fname})"]
            if show_source:
                row.append(s.source or "-")
            row += [
                fmt_time(s.created or s.updated, True),
                counts_str,
                f"`{s.id}`",
                _escape_cell(s.display_title()),
            ]
            if has_orig:
                orig = s.distinct_original_title()
                row.append(_escape_cell(orig) if orig else "-")
            idx_lines.append("| " + " | ".join(row) + " |")

        idx_text = "\n".join(idx_lines).rstrip() + "\n"
        idx_status = _write_if_changed(out_dir / "INDEX.md", idx_text)

        stale = sorted(
            p.name for p in out_dir.iterdir()
            if p.is_file() and re.fullmatch(r"\d{3,}\.md", p.name) and int(p.stem) > len(sessions)
        )

        if stats["created"] == 0 and stats["updated"] == 0 and idx_status == "skipped":
            print(f"目录 {out_dir} 无变化  ({len(sessions)} 个会话{source_summary}，全部跳过)")
        else:
            parts = [
                f"{label} {stats[key]}"
                for key, label in (("created", "新增"), ("updated", "更新"), ("skipped", "跳过"))
                if stats[key]
            ]
            idx_label = {"created": "已创建", "updated": "已更新", "skipped": "无变化"}[idx_status]
            print(
                f"已同步到目录 {out_dir}  ({', '.join(parts)}, INDEX.md {idx_label}"
                f"{source_summary}, 共 {total_chars} 字符)"
            )
        if stale:
            span = stale[0] if len(stale) == 1 else f"{stale[0]}..{stale[-1]}"
            print(
                f"提示：目录 {out_dir} 中残留 {len(stale)} 个旧编号文件（{span}），"
                "当前导出会话数少于历史最大值，请确认是否存在未读取或已归档/删除的会话。",
                file=sys.stderr,
            )
        return

    # Single-file or stdout mode
    lines = [
        f"# {app_name} 会话导出",
        "",
        f"- 范围: {scope_desc}",
        f"- 会话数: {len(sessions)}{source_summary}",
        f"- 模式: {mode}",
        "",
        "---",
        "",
    ]
    for i, s in enumerate(sessions, 1):
        render_session(s, args, lines, level=2, label=f"会话 {i}", show_source=show_source)
        lines.append("---")
        lines.append("")

    text = "\n".join(lines).rstrip() + "\n"
    out_spec = args.output if args.output is not None else f"{default_prefix}-export.md"
    if out_spec == "-":
        _write_stdout(text)
    else:
        out = Path(out_spec).expanduser()
        status = _write_if_changed(out, text)
        if status == "skipped":
            print(f"文件 {out} 无变化  ({len(sessions)} 个会话{source_summary}，已跳过)")
        else:
            print(f"已写入 {out}  ({len(sessions)} 个会话{source_summary}, {len(text)} 字符)")
