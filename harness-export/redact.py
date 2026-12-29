#!/usr/bin/env python3
"""面向公开仓库的通用确定性脱敏过滤脚本（纯 Python 标准库）。

配合 all.py 使用：优先用规则将隐私/密钥/内网信息直接替换为 [REDACTED]，
保留原始对话与文档文本不被 LLM 改写，仅在存在语境型疑难片段时由人工或 AI 小范围复核。

用法示例:
    # 过滤 chat-export 目录（自动剥离 session/工作区元数据，支持剔除指定序号并重编号）
    python redact.py --chat-export --drop 4,7 -i .\\chat-export -o .\\out\\chat-export

    # 过滤单个文件或普通文档目录
    python redact.py -i .\\prompts -o .\\out\\prompts

    # 附加项目级临时词条或自定义替换（不改全局规则文件）
    python redact.py --extra-literal 某昵称 --extra-replace OLD_SUFFIX=EXAMPLE_SUFFIX -i src -o dst

    # 仅审计目录是否残留敏感命中（退出码 0 表示通过，1 表示仍有命中）
    python redact.py --verify .\\out
"""

from __future__ import annotations

import argparse
import collections
import difflib
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

DEFAULT_RULES_PATH = Path(__file__).with_name("redact-rules.local.json")

TEXT_EXTENSIONS = {
    ".md", ".txt", ".json", ".toml", ".yaml", ".yml", ".ini", ".cfg", ".conf",
    ".py", ".ts", ".tsx", ".js", ".jsx", ".css", ".html", ".xml", ".svg",
    ".cs", ".csproj", ".sln", ".rs", ".go", ".sh", ".ps1", ".bat", ".service",
    ".env", ".example", ".gitignore", ".manifest",
}

SKIP_DIR_NAMES = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
    "bin", "obj", ".vs", "dist", "target",
}

BUILTIN_REGEX_RULES: list[dict[str, str]] = [
    # Markdown file:/// links -> inline code of link text (avoids leaking absolute local paths & broken links)
    {
        "name": "md_file_uri_link",
        "pattern": r"\[([^\]]+)\]\(file:///[^)\s]+\)",
        "replacement": r"`\1`",
        "flags": "i",
    },
    # Bare file:/// URIs
    {
        "name": "bare_file_uri",
        "pattern": r"file:///[^\s`\"'<>)\]]+",
        "replacement": "[REDACTED]",
        "flags": "i",
    },
    # Telegram Bot Token
    {
        "name": "tg_bot_token",
        "pattern": r"\b\d{8,10}:[A-Za-z0-9_-]{30,50}\b",
        "replacement": "[REDACTED]",
        "flags": "",
    },
    # Telegram supergroup / channel ID (-100xxxxxxxxxx)
    {
        "name": "tg_channel_id",
        "pattern": r"(?<![\w-])\-100\d{9,13}\b",
        "replacement": "[REDACTED]",
        "flags": "",
    },
    # API keys / GitHub tokens / JWT / Bearer
    {
        "name": "secret_token",
        "pattern": r"\b(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b",
        "replacement": "[REDACTED]",
        "flags": "",
    },
    {
        "name": "bearer_token",
        "pattern": r"\b(Bearer\s+)[A-Za-z0-9._-]{16,}\b",
        "replacement": r"\1[REDACTED]",
        "flags": "i",
    },
    # Xiaohongshu xsec_token query/json values
    {
        "name": "xsec_token",
        "pattern": r"(xsec_token[\"']?\s*[:=]\s*[\"']?)[A-Za-z0-9_%+-]{16,}",
        "replacement": r"\1[REDACTED]",
        "flags": "i",
    },
    # Private RFC1918 & Tailscale CGNAT IPs (10.x, 192.168.x, 100.64-127.x), excluding 127.0.0.1 / 0.0.0.0
    {
        "name": "lan_ip_unc",
        "pattern": r"\\\\(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3})(?:\\[^\s`\"'<>)\]]*)?",
        "replacement": "[REDACTED]",
        "flags": "",
    },
    {
        "name": "lan_ip",
        "pattern": r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3})\b",
        "replacement": "[REDACTED]",
        "flags": "",
    },
    # MAC address
    {
        "name": "mac_address",
        "pattern": r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b",
        "replacement": "[REDACTED]",
        "flags": "",
    },
    # Real emails (ignore synthetic example.* / localhost / noreply)
    {
        "name": "email",
        "pattern": r"\b[A-Za-z0-9._%+-]+@(?!example\.(?:com|org|net|invalid)\b|localhost\b|users\.noreply\.github\.com\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        "replacement": "[REDACTED]",
        "flags": "i",
    },
]


def _compile_flags(flag_str: str) -> int:
    flags = 0
    for ch in flag_str.lower():
        if ch == "i":
            flags |= re.IGNORECASE
        elif ch == "m":
            flags |= re.MULTILINE
        elif ch == "s":
            flags |= re.DOTALL
    return flags


def load_rules(
    rules_path: Path | None,
    extra_literals: list[str],
    extra_replaces: list[str],
    extra_rules_paths: list[Path],
) -> list[tuple[str, re.Pattern[str], str]]:
    """Build ordered list of (rule_name, compiled_regex, replacement)."""
    raw_rules: list[dict[str, str]] = []

    def _load_file(p: Path) -> None:
        if not p.exists():
            return
        data = json.loads(p.read_text(encoding="utf-8"))
        # Process custom regexes first (often more specific than literals)
        for item in data.get("regexes", []):
            raw_rules.append({
                "name": item["name"],
                "pattern": item["pattern"],
                "replacement": item.get("replacement", "[REDACTED]"),
                "flags": item.get("flags", ""),
            })
        # Then literal replacements (longest first so substrings don't shadow longer phrases)
        for item in sorted(data.get("literals", []), key=lambda x: len(x["text"] if isinstance(x, dict) else x), reverse=True):
            if isinstance(item, dict):
                text = item["text"]
                repl = item.get("replacement", "[REDACTED]")
                name = item.get("name", f"literal:{text[:20]}")
                word_boundary = item.get("word_boundary", False)
                case_insensitive = item.get("ignore_case", True)
            else:
                text = str(item)
                repl = "[REDACTED]"
                name = f"literal:{text[:20]}"
                word_boundary = False
                case_insensitive = True
            if not text:
                continue
            pat = re.escape(text)
            if word_boundary:
                pat = rf"\b{pat}\b"
            raw_rules.append({
                "name": name,
                "pattern": pat,
                "replacement": repl,
                "flags": "i" if case_insensitive else "",
            })

    # Project-specific extra rules take highest priority
    for pair in extra_replaces:
        if "=" not in pair:
            sys.exit(f"--extra-replace 必须为 OLD=NEW 格式：{pair}")
        old, new = pair.split("=", 1)
        raw_rules.append({
            "name": f"extra_replace:{old[:20]}",
            "pattern": re.escape(old),
            "replacement": new,
            "flags": "",
        })
    for lit in sorted(extra_literals, key=len, reverse=True):
        if lit:
            raw_rules.append({
                "name": f"extra_literal:{lit[:20]}",
                "pattern": re.escape(lit),
                "replacement": "[REDACTED]",
                "flags": "i",
            })
    for ep in extra_rules_paths:
        if not ep.exists():
            sys.exit(f"附加规则文件不存在：{ep}")
        _load_file(ep)

    if rules_path:
        _load_file(rules_path)

    # Built-in generic rules
    raw_rules.extend(BUILTIN_REGEX_RULES)

    compiled: list[tuple[str, re.Pattern[str], str]] = []
    for r in raw_rules:
        compiled.append((r["name"], re.compile(r["pattern"], _compile_flags(r.get("flags", ""))), r["replacement"]))
    return compiled


def apply_rules(text: str, rules: list[tuple[str, re.Pattern[str], str]]) -> tuple[str, dict[str, int]]:
    hits: dict[str, int] = {}
    out = text
    for name, rx, repl in rules:
        out, count = rx.subn(repl, out)
        if count:
            hits[name] = hits.get(name, 0) + count
    return out, hits


def _parse_int_set(spec: str | None) -> set[int]:
    if not spec:
        return set()
    res: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            res.update(range(int(a), int(b) + 1))
        else:
            res.add(int(part))
    return res


def _clean_chat_session_header(text: str, new_index: int) -> str:
    """Strip private session metadata (- session / - 工作区) and renumber heading."""
    lines = text.splitlines()
    out: list[str] = []
    in_header = True
    for i, line in enumerate(lines):
        if i == 0 and line.startswith("# 会话 "):
            line = re.sub(r"^# 会话 \d+\b", f"# 会话 {new_index}", line)
            out.append(line)
            continue
        if in_header:
            if line.startswith("## "):
                in_header = False
                out.append(line)
                continue
            if re.match(r"^- (?:session|工作区|工作目录):\s*", line):
                continue
        out.append(line)
    # Collapse excess blank lines in header
    result = "\n".join(out)
    return result + ("\n" if text.endswith("\n") else "")


def _rebuild_chat_index(
    index_text: str,
    kept_map: list[tuple[int, int, str]],  # (old_idx, new_idx, new_filename)
    rules: list[tuple[str, re.Pattern[str], str]],
) -> tuple[str, dict[str, int]]:
    """Rebuild INDEX.md cleanly: remove scope & Session ID column, renumber kept rows, zero redaction disclaimers."""
    old_to_new = {old: (new, fn) for old, new, fn in kept_map}
    lines = index_text.splitlines()
    mode_line = ""
    table_header_cols: list[str] = []
    session_id_col: int | None = None
    kept_rows: list[tuple[int, list[str]]] = []
    source_counts: collections.Counter[str] = collections.Counter()

    for line in lines:
        if line.startswith("- 模式:"):
            mode_line = line
        elif line.startswith("| 序号 |") or line.startswith("| # |"):
            cols = [c.strip() for c in line.strip().strip("|").split("|")]
            for idx, col in enumerate(cols):
                if col.lower() == "session id":
                    session_id_col = idx
            table_header_cols = [c for idx, c in enumerate(cols) if idx != session_id_col]
        elif re.match(r"^\|\s*\d+\s*\|", line):
            cols = [c.strip() for c in line.strip().strip("|").split("|")]
            old_num = int(cols[0])
            if old_num not in old_to_new:
                continue
            new_num, new_fn = old_to_new[old_num]
            cols[0] = str(new_num)
            cols[1] = f"[{new_fn}]({new_fn})"
            if len(cols) >= 3:
                source_counts[cols[2]] += 1
            filtered = [c for idx, c in enumerate(cols) if idx != session_id_col]
            kept_rows.append((new_num, filtered))

    kept_rows.sort(key=lambda x: x[0])
    out_lines = ["# 对话记录索引", ""]
    if source_counts:
        breakdown = "，".join(f"{k}: {v}" for k, v in source_counts.items())
        out_lines.append(f"- 会话数: {len(kept_rows)}（{breakdown}）")
    else:
        out_lines.append(f"- 会话数: {len(kept_rows)}")
    if mode_line:
        out_lines.append(mode_line)
    out_lines.append("")

    if table_header_cols:
        out_lines.append("| " + " | ".join(table_header_cols) + " |")
        out_lines.append("| " + " | ".join("---" for _ in table_header_cols) + " |")
        for _, cols in kept_rows:
            out_lines.append("| " + " | ".join(cols) + " |")

    rebuilt = "\n".join(out_lines) + "\n"
    return apply_rules(rebuilt, rules)


def process_chat_export(
    src_dir: Path,
    dst_dir: Path,
    rules: list[tuple[str, re.Pattern[str], str]],
    drop_nums: set[int],
    keep_nums: set[int],
    dry_run: bool,
    show_diff: bool,
) -> dict[str, dict[str, int]]:
    session_files = sorted(
        (p for p in src_dir.iterdir() if p.is_file() and re.fullmatch(r"\d+\.md", p.name)),
        key=lambda p: int(p.stem),
    )
    if not session_files:
        sys.exit(f"未在 {src_dir} 中找到编号会话文件（如 001.md）。")

    width = max(3, len(session_files[-1].stem))
    kept_files: list[tuple[int, Path]] = []
    for p in session_files:
        num = int(p.stem)
        if keep_nums and num not in keep_nums:
            continue
        if num in drop_nums:
            continue
        kept_files.append((num, p))

    if not dry_run:
        dst_dir.mkdir(parents=True, exist_ok=True)
        # Clean stale numbered files in dst_dir so renumbering never leaves orphan files
        for old_p in dst_dir.iterdir():
            if old_p.is_file() and (re.fullmatch(r"\d+\.md", old_p.name) or old_p.name == "INDEX.md"):
                old_p.unlink()

    report: dict[str, dict[str, int]] = {}
    kept_map: list[tuple[int, int, str]] = []

    for new_idx, (old_idx, src_p) in enumerate(kept_files, 1):
        new_name = f"{new_idx:0{width}d}.md"
        kept_map.append((old_idx, new_idx, new_name))
        raw = src_p.read_text(encoding="utf-8")
        cleaned = _clean_chat_session_header(raw, new_idx)
        redacted, hits = apply_rules(cleaned, rules)
        report[f"{src_p.name} -> {new_name}"] = hits
        if show_diff and raw != redacted:
            diff = difflib.unified_diff(
                raw.splitlines(keepends=True),
                redacted.splitlines(keepends=True),
                fromfile=str(src_p),
                tofile=str(dst_dir / new_name),
                n=1,
            )
            sys.stdout.writelines(diff)
        if not dry_run:
            (dst_dir / new_name).write_text(redacted, encoding="utf-8")

    index_p = src_dir / "INDEX.md"
    if index_p.exists():
        raw_idx = index_p.read_text(encoding="utf-8")
        redacted_idx, idx_hits = _rebuild_chat_index(raw_idx, kept_map, rules)
        report["INDEX.md"] = idx_hits
        if not dry_run:
            (dst_dir / "INDEX.md").write_text(redacted_idx, encoding="utf-8")

    return report


def is_text_file(p: Path) -> bool:
    if p.suffix.lower() in TEXT_EXTENSIONS or p.name in {".gitignore", ".env.example", "Makefile", "Dockerfile"}:
        return True
    return False


def process_generic(
    src: Path,
    dst: Path,
    rules: list[tuple[str, re.Pattern[str], str]],
    dry_run: bool,
    show_diff: bool,
) -> dict[str, dict[str, int]]:
    report: dict[str, dict[str, int]] = {}
    if src.is_file():
        raw = src.read_text(encoding="utf-8")
        redacted, hits = apply_rules(raw, rules)
        report[src.name] = hits
        if show_diff and raw != redacted:
            diff = difflib.unified_diff(
                raw.splitlines(keepends=True),
                redacted.splitlines(keepends=True),
                fromfile=str(src),
                tofile=str(dst),
                n=1,
            )
            sys.stdout.writelines(diff)
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(redacted, encoding="utf-8")
        return report

    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if any(part in SKIP_DIR_NAMES for part in rel.parts):
            continue
        if p.is_dir():
            continue
        out_p = dst / rel
        if is_text_file(p):
            raw = p.read_text(encoding="utf-8")
            redacted, hits = apply_rules(raw, rules)
            report[str(rel)] = hits
            if show_diff and raw != redacted:
                diff = difflib.unified_diff(
                    raw.splitlines(keepends=True),
                    redacted.splitlines(keepends=True),
                    fromfile=str(p),
                    tofile=str(out_p),
                    n=1,
                )
                sys.stdout.writelines(diff)
            if not dry_run:
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(redacted, encoding="utf-8")
        elif not dry_run:
            out_p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, out_p)
    return report


def verify_directory(
    target: Path,
    rules: list[tuple[str, re.Pattern[str], str]],
    show_matches: bool,
) -> int:
    total_hits = 0
    files = [target] if target.is_file() else sorted(target.rglob("*"))
    for p in files:
        if p.is_dir():
            continue
        rel = p.name if target.is_file() else str(p.relative_to(target))
        if not target.is_file() and any(part in SKIP_DIR_NAMES for part in p.relative_to(target).parts):
            continue
        if not is_text_file(p):
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for lineno, line in enumerate(text.splitlines(), 1):
            for name, rx, _ in rules:
                for m in rx.finditer(line):
                    total_hits += 1
                    if show_matches:
                        snippet = m.group(0)[:60]
                        print(f"  [HIT] {rel}:{lineno} ({name}): {snippet!r}")
                    else:
                        print(f"  [HIT] {rel}:{lineno} ({name})")
    return total_hits


def main() -> None:
    ap = argparse.ArgumentParser(description="面向公开仓库的确定性脱敏过滤与审计工具。")
    ap.add_argument("-i", "--input", type=Path, help="源文件或源目录")
    ap.add_argument("-o", "--output", type=Path, help="目标文件或目标目录")
    ap.add_argument("--chat-export", action="store_true", help="按 all.py --split 导出的会话目录模式处理（去 session/工作区、支持 --drop/--keep 重编号）")
    ap.add_argument("--drop", default=None, help="chat-export 模式下要剔除的会话序号（逗号或区间，如 4,7）")
    ap.add_argument("--keep", default=None, help="chat-export 模式下仅保留的会话序号（如 1-3,5-6）")
    ap.add_argument("--rules", type=Path, default=DEFAULT_RULES_PATH, help=f"本地规则 JSON 路径（默认：{DEFAULT_RULES_PATH}）")
    ap.add_argument("--extra-rules", type=Path, action="append", default=[], help="额外项目规则 JSON（可多次指定）")
    ap.add_argument("--extra-literal", action="append", default=[], help="附加字面敏感词，替换为 [REDACTED]（可多次指定）")
    ap.add_argument("--extra-replace", action="append", default=[], help="附加精确替换 OLD=NEW（可多次指定）")
    ap.add_argument("--dry-run", action="store_true", help="试运行，不写入目标文件")
    ap.add_argument("--diff", action="store_true", help="打印 unified diff")
    ap.add_argument("--verify", type=Path, default=None, help="只读审计模式：扫描目标路径是否残留规则命中")
    ap.add_argument("--show-matches", action="store_true", help="配合 --verify 打印命中片段（默认仅输出文件/行号/规则名）")
    args = ap.parse_args()

    rules = load_rules(args.rules, args.extra_literal, args.extra_replace, args.extra_rules)

    if args.verify:
        if not args.verify.exists():
            sys.exit(f"审计路径不存在：{args.verify}")
        hits = verify_directory(args.verify, rules, args.show_matches)
        if hits == 0:
            print(f"[PASS] {args.verify}: 0 sensitive hits.")
            sys.exit(0)
        print(f"[FAIL] {args.verify}: {hits} hit(s) found.")
        sys.exit(1)

    if not args.input or not args.output:
        sys.exit("请指定 -i/--input 与 -o/--output，或使用 --verify <path>。")
    if not args.input.exists():
        sys.exit(f"输入路径不存在：{args.input}")

    if args.chat_export:
        report = process_chat_export(
            args.input,
            args.output,
            rules,
            _parse_int_set(args.drop),
            _parse_int_set(args.keep),
            args.dry_run,
            args.diff,
        )
    else:
        report = process_generic(args.input, args.output, rules, args.dry_run, args.diff)

    total = 0
    for fname, hits in report.items():
        subtotal = sum(hits.values())
        total += subtotal
        detail = ", ".join(f"{k}={v}" for k, v in sorted(hits.items())) if hits else "clean"
        print(f"  {fname}: {subtotal} ({detail})")
    tag = "DRY-RUN" if args.dry_run else "DONE"
    print(f"[{tag}] Processed {len(report)} file(s), {total} replacement(s).")


if __name__ == "__main__":
    main()
