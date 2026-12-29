#!/usr/bin/env python3
"""Windows AI Harness 项目/会话干净迁移工具（Codex / Antigravity / WorkBuddy，纯标准库）。

仅读写各 Harness 的本地数据库与状态文件，不移动磁盘上的项目源码目录。
支持整项融合（merge）与多会话交互式挑选迁移（pick），内置进程退出等待、自动快照备份与一键回滚。

用法示例:
    python move.py list                                          # 列出三端全部已注册项目
    python move.py list --src C:\\work\\my-app                     # 列出指定项目在三端的会话
    python move.py merge --src C:\\work\\my-app --dst D:\\repo\\mono          # Dry-run 预览整项融合
    python move.py merge --src C:\\work\\my-app --dst D:\\repo\\mono --apply  # 实际执行（自动等待客户端退出）
    python move.py pick  --src C:\\work\\misc   --dst D:\\repo\\mono          # 交互式勾选会话迁移
    python move.py rollback --list                               # 查看备份快照
    python move.py rollback                                      # 回滚最近一次迁移快照
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import agy
import codex
import wb
from _common import (
    BACKUP_ROOT,
    HARNESS_DISPLAY,
    BackupManager,
    MigrationPlan,
    SessionInfo,
    clean_input_path,
    detect_running_harness_processes,
    select_sessions_interactive,
    to_win_path,
    wait_for_harnesses_exit,
)

ALL_HARNESSES = ("codex", "agy", "wb")

ADAPTERS = {
    "codex": codex,
    "agy": agy,
    "wb": wb,
}


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _parse_only(raw: str | None) -> list[str]:
    if not raw:
        return list(ALL_HARNESSES)
    out = [x.strip().lower() for x in raw.split(",") if x.strip()]
    bad = [x for x in out if x not in ALL_HARNESSES]
    if bad:
        sys.exit(f"未知的 harness：{', '.join(bad)}（可选：{', '.join(ALL_HARNESSES)}）")
    return out


def _print_plan(plans: list[MigrationPlan], src_win: str, dst_win: str) -> list[MigrationPlan]:
    print("\n" + "=" * 78)
    print(f"迁移计划预览：{src_win}  ==>  {dst_win}")
    print("=" * 78)

    runnable: list[MigrationPlan] = []
    for p in plans:
        header = f"[{p.harness}] {HARNESS_DISPLAY[p.harness]}"
        if not p.has_work and not p.warnings:
            print(f"\n{header}: 未找到匹配源项目或会话，跳过。")
            continue

        print(f"\n{header}:")
        if p.src_project:
            print(f"  源项目: {p.src_project.name} ({p.src_project.id}) -> {p.src_project.primary_path}")
        else:
            print(f"  源路径: {src_win}（无独立项目注册记录）")

        if p.dst_project:
            print(f"  目标项目: {p.dst_project.name} ({p.dst_project.id}) -> {p.dst_project.primary_path}")
        elif p.create_target:
            print(f"  目标项目: [将新建] {p.target_name or Path(dst_win).name} -> {dst_win}")
        else:
            print(f"  目标项目: [未注册] {dst_win}")

        for w in p.warnings:
            print(f"  [!] 提示: {w}")

        if p.has_work and (p.dst_project is not None or p.create_target):
            runnable.append(p)
            if p.sessions:
                print(f"  待迁移会话 ({len(p.sessions)} 主 + {len(p.subagent_sessions)} 子，按创建时间升序):")
                for idx, s in enumerate(p.sessions, 1):
                    sub_s = f" (+{len(s.subagent_ids)}子)" if s.subagent_ids else ""
                    print(f"    {idx:>2}. {s.created_str()} | {s.display_title(46)} | {s.id[:8]}{sub_s}")
            print("  执行动作:")
            for act in p.actions:
                print(f"    - {act}")

    print("\n" + "-" * 78)
    total_main = sum(len(p.sessions) for p in runnable)
    total_sub = sum(len(p.subagent_sessions) for p in runnable)
    print(f"合计可执行 Harness: {[p.harness for p in runnable]} | {total_main} 条主会话 + {total_sub} 条子会话")
    return runnable


def _execute_plans(
    runnable: list[MigrationPlan],
    *,
    src_win: str,
    dst_win: str,
    mode: str,
    no_wait: bool,
) -> int:
    if not runnable:
        print("\n没有可执行的迁移任务。")
        return 0

    harnesses = [p.harness for p in runnable]
    if not wait_for_harnesses_exit(harnesses, no_wait=no_wait):
        return 2

    label = f"{mode}_{Path(src_win).name}_to_{Path(dst_win).name}"
    backup = BackupManager(label)
    backup.start(
        harnesses,
        {"mode": mode, "src": src_win, "dst": dst_win},
    )
    print(f"\n[备份] 快照目录：{backup.snapshot_dir}")

    all_ok = True
    for plan in runnable:
        adapter = ADAPTERS[plan.harness]
        try:
            res = adapter.apply_plan(plan, backup)
        except Exception as exc:
            all_ok = False
            print(f"\n[ERROR] [{plan.harness}] 执行失败：{exc}")
            print(f"可使用以下命令回滚全部改动：\n  python {Path(__file__).name} rollback \"{backup.snapshot_dir}\"")
            return 1

        status = "OK" if res.ok else "FAIL"
        print(f"\n[{status}] {HARNESS_DISPLAY[plan.harness]}: 迁移 {res.moved_sessions} 主 + {res.moved_subagents} 子会话")
        for d in res.details:
            print(f"  - {d}")
        for w in res.warnings:
            print(f"  [!] {w}")
        if not res.ok:
            all_ok = False
            print(f"  [ERROR] {res.error}")

    print("\n" + "=" * 78)
    if all_ok:
        print("[完成] 所有迁移已干净落盘，现在可以重新打开对应 Harness 验证结果。")
        print(f"如需撤回，可执行：python {Path(__file__).name} rollback \"{backup.snapshot_dir}\"")
        return 0
    return 1


def cmd_list(args: argparse.Namespace) -> int:
    enabled = _parse_only(args.only)
    if args.src:
        src_win = to_win_path(clean_input_path(args.src))
        print(f"项目会话列表（按创建时间升序）：{src_win}\n")
        total = 0
        for h in enabled:
            ad = ADAPTERS[h]
            if not ad.is_available():
                continue
            proj = ad.find_project_by_path(src_win)
            u_list, sub_list = ad.list_sessions(proj, src_win)
            if not proj and not u_list:
                continue
            pname = f"{proj.name} ({proj.id})" if proj else "(未注册项目)"
            print(f"[{h}] {pname} — {len(u_list)} 主会话, {len(sub_list)} 子会话")
            for idx, s in enumerate(u_list, 1):
                sub_s = f" (+{len(s.subagent_ids)}子)" if s.subagent_ids else ""
                print(f"  {idx:>2}. {s.created_str()} | {s.display_title(48):<48} | {s.id[:8]}{sub_s}")
            print()
            total += len(u_list)
        if total == 0:
            print("未在所选 Harness 中找到匹配该路径的会话。")
        return 0

    # List all registered projects per harness
    running = detect_running_harness_processes(enabled)
    for h in enabled:
        ad = ADAPTERS[h]
        if not ad.is_available():
            print(f"[{h}] (未安装或无本地数据)\n")
            continue
        run_tag = " [运行中]" if h in running else " [已退出]"
        projs = ad.list_projects()
        print(f"=== [{h}] {HARNESS_DISPLAY[h]}{run_tag} ({len(projs)} 个项目) ===")
        for p in projs:
            flag = " [Cloud]" if p.extra.get("has_chatgpt_backing") else ""
            print(f"  - {p.name:<28} | {p.session_count:>3} 会话 | {p.primary_path}{flag}")
        print()
    return 0


def _resolve_missing_targets(
    plans: list[MigrationPlan],
    *,
    src_win: str,
    dst_win: str,
    mode: str,
    selected_by_harness: dict[str, set[str]] | None,
    create_target: bool,
    no_create_target: bool,
    target_name: str | None,
) -> list[MigrationPlan]:
    """Prompt interactively per harness when source exists but target project does not yet exist."""
    if create_target or no_create_target or not sys.stdin.isatty():
        return plans

    default_name = (target_name or "").strip() or Path(dst_win).name
    resolved: list[MigrationPlan] = []
    for p in plans:
        if not p.needs_target_creation:
            resolved.append(p)
            continue
        sub_note = f" + {len(p.subagent_sessions)} 子" if p.subagent_sessions else ""
        src_desc = f"'{p.src_project.name}'" if p.src_project else src_win
        print(
            f"\n[{p.harness}] {HARNESS_DISPLAY[p.harness]}: "
            f"源项目 {src_desc} 有 {len(p.sessions)} 主{sub_note}会话，但目标路径 {dst_win} 尚未注册为项目。"
        )
        try:
            ans = input(
                f"是否在 {HARNESS_DISPLAY[p.harness]} 中新建目标项目（默认名称 \"{default_name}\"）？[Y/n] "
            ).strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n[已取消]")
            sys.exit(0)
        if ans in ("", "y", "yes"):
            try:
                custom = input(f"目标项目名称（回车默认 \"{default_name}\"）：").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n[已取消]")
                sys.exit(0)
            chosen_name = custom or default_name
            rebuilt = ADAPTERS[p.harness].build_plan(
                src_win,
                dst_win,
                mode=mode,
                selected_ids=selected_by_harness.get(p.harness) if selected_by_harness else None,
                create_target=True,
                target_name=chosen_name,
            )
            resolved.append(rebuilt)
        else:
            resolved.append(p)
    return resolved


def cmd_merge(args: argparse.Namespace) -> int:
    enabled = _parse_only(args.only)
    src_win = to_win_path(clean_input_path(args.src))
    dst_win = to_win_path(clean_input_path(args.dst))

    if not Path(dst_win).is_dir() and not args.force_missing_dst:
        sys.exit(
            f"[中止] 目标目录在磁盘上不存在：{dst_win}\n"
            "本工具仅修改 Harness 数据库、不移动磁盘文件；请先确认目录位置，或加 --force-missing-dst 强制继续。"
        )

    plans = [
        ADAPTERS[h].build_plan(
            src_win,
            dst_win,
            mode="merge",
            create_target=args.create_target,
            target_name=args.target_name,
        )
        for h in enabled
    ]
    plans = _resolve_missing_targets(
        plans,
        src_win=src_win,
        dst_win=dst_win,
        mode="merge",
        selected_by_harness=None,
        create_target=args.create_target,
        no_create_target=args.no_create_target,
        target_name=args.target_name,
    )
    runnable = _print_plan(plans, src_win, dst_win)

    if not args.apply:
        if runnable:
            need_create_flag = args.create_target or any(p.create_target for p in runnable)
            extra_flags = " --create-target" if need_create_flag else ""
            chosen_names = {p.target_name for p in runnable if p.create_target and p.target_name}
            if args.target_name:
                extra_flags += f' --target-name "{args.target_name}"'
            elif len(chosen_names) == 1 and next(iter(chosen_names)) != Path(dst_win).name:
                extra_flags += f' --target-name "{next(iter(chosen_names))}"'
            only_flag = f" --only {args.only}" if args.only else ""
            print(
                "\n[Dry-Run] 以上仅为只读预览，未修改任何文件。\n"
                f'确认无误后执行：\n  python "{Path(__file__).resolve()}" merge '
                f'--src "{src_win}" --dst "{dst_win}"{only_flag}{extra_flags} --apply'
            )
        return 0

    return _execute_plans(runnable, src_win=src_win, dst_win=dst_win, mode="merge", no_wait=args.no_wait)


def cmd_pick(args: argparse.Namespace) -> int:
    enabled = _parse_only(args.only)
    src_win = to_win_path(clean_input_path(args.src))
    dst_win = to_win_path(clean_input_path(args.dst))

    if not Path(dst_win).is_dir() and not args.force_missing_dst:
        sys.exit(
            f"[中止] 目标目录在磁盘上不存在：{dst_win}\n"
            "请先确认目录位置，或加 --force-missing-dst 强制继续。"
        )

    all_sessions: list[SessionInfo] = []
    for h in enabled:
        ad = ADAPTERS[h]
        if not ad.is_available():
            continue
        proj = ad.find_project_by_path(src_win)
        u_list, _ = ad.list_sessions(proj, src_win)
        all_sessions.extend(u_list)

    if not all_sessions:
        sys.exit(f"未在 {enabled} 中找到属于 {src_win} 的会话。")

    if args.sessions:
        prefixes = [x.strip().lower() for x in args.sessions.split(",") if x.strip()]
        picked: list[SessionInfo] = []
        for s in all_sessions:
            if any(s.id.lower().startswith(pref) for pref in prefixes):
                picked.append(s)
        if not picked:
            sys.exit(f"未找到 ID 前缀匹配 {prefixes} 的会话。")
        interactive_mode = False
    else:
        picked = select_sessions_interactive(all_sessions, src_win, dst_win)
        if not picked:
            return 0
        interactive_mode = True

    by_harness: dict[str, set[str]] = {}
    for s in picked:
        by_harness.setdefault(s.harness, set()).add(s.id)

    plans = [
        ADAPTERS[h].build_plan(
            src_win,
            dst_win,
            mode="pick",
            selected_ids=by_harness.get(h, set()),
            create_target=args.create_target,
            target_name=args.target_name,
        )
        for h in enabled
        if h in by_harness
    ]
    plans = _resolve_missing_targets(
        plans,
        src_win=src_win,
        dst_win=dst_win,
        mode="pick",
        selected_by_harness=by_harness,
        create_target=args.create_target,
        no_create_target=args.no_create_target,
        target_name=args.target_name,
    )
    runnable = _print_plan(plans, src_win, dst_win)

    do_apply = args.apply
    if not do_apply and interactive_mode and runnable:
        try:
            ans = input("\n是否立即执行以上迁移（将自动检测并等待客户端退出 + 先备份快照）？[y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            ans = "n"
        do_apply = ans in ("y", "yes")

    if not do_apply:
        if runnable:
            ids_arg = ",".join(s.id[:8] for s in picked)
            need_create_flag = args.create_target or any(p.create_target for p in runnable)
            extra_flags = " --create-target" if need_create_flag else ""
            if args.target_name:
                extra_flags += f' --target-name "{args.target_name}"'
            only_flag = f" --only {args.only}" if args.only else ""
            print(
                "\n[Dry-Run] 未修改任何文件。确认后可执行：\n"
                f'  python "{Path(__file__).resolve()}" pick '
                f'--src "{src_win}" --dst "{dst_win}" --sessions {ids_arg}{only_flag}{extra_flags} --apply'
            )
        return 0

    return _execute_plans(runnable, src_win=src_win, dst_win=dst_win, mode="pick", no_wait=args.no_wait)


def cmd_rollback(args: argparse.Namespace) -> int:
    snaps = BackupManager.list_snapshots(BACKUP_ROOT)
    if args.list or (not args.snapshot and not snaps):
        if not snaps:
            print(f"未在 {BACKUP_ROOT} 中找到任何备份快照。")
            return 0
        print(f"可用备份快照（共 {len(snaps)} 个，位于 {BACKUP_ROOT}）：\n")
        for idx, sd in enumerate(snaps, 1):
            meta = {}
            try:
                meta = json.loads((sd / "manifest.json").read_text(encoding="utf-8"))
            except Exception:
                pass
            m = meta.get("meta") or {}
            print(
                f"  {idx:>2}. {sd.name} | harnesses={meta.get('harnesses')} | "
                f"{m.get('mode', '')} {m.get('src', '')} -> {m.get('dst', '')}"
            )
        return 0

    target_snap = Path(clean_input_path(args.snapshot)) if args.snapshot else snaps[0]
    if not target_snap.is_dir():
        cand = BACKUP_ROOT / target_snap.name
        if cand.is_dir():
            target_snap = cand
        else:
            sys.exit(f"找不到快照目录：{target_snap}")

    print(f"准备回滚快照：{target_snap}")
    ok = BackupManager.restore(target_snap, no_wait=args.no_wait)
    if ok:
        print("[完成] 已从快照完整恢复所有数据库与文件。")
        return 0
    return 2


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="move.py",
        description="Windows AI Harness 项目/会话干净迁移工具（Codex / Antigravity / WorkBuddy）",
    )
    sub = ap.add_subparsers(dest="cmd")

    p_list = sub.add_parser("list", help="列出所有项目，或列出指定项目内的会话")
    p_list.add_argument("--src", default=None, help="指定源项目路径以列出其会话")
    p_list.add_argument("--only", default=None, help="仅处理指定 harness（逗号分隔：codex,agy,wb）")
    p_list.set_defaults(func=cmd_list)

    p_merge = sub.add_parser("merge", help="整项融合：将源项目全部会话合并进目标已有项目并清理源项目")
    p_merge.add_argument("--src", required=True, help="源项目目录路径")
    p_merge.add_argument("--dst", required=True, help="目标项目根目录路径")
    p_merge.add_argument("--only", default=None, help="仅处理指定 harness（逗号分隔：codex,agy,wb）")
    p_merge.add_argument("--create-target", action="store_true", help="目标项目未注册时直接新建（默认交互询问）")
    p_merge.add_argument("--no-create-target", action="store_true", help="目标项目未注册时直接跳过，不询问")
    p_merge.add_argument("--target-name", default=None, help="新建目标项目时的自定义名称（默认末级文件夹名）")
    p_merge.add_argument("--apply", action="store_true", help="执行实际写入（默认仅为 dry-run 预览）")
    p_merge.add_argument("--no-wait", action="store_true", help="若客户端运行中则直接中止而非轮询等待退出")
    p_merge.add_argument("--force-missing-dst", action="store_true", help="允许目标目录尚未在磁盘存在")
    p_merge.set_defaults(func=cmd_merge)

    p_pick = sub.add_parser("pick", help="部分会话迁移：交互勾选或指定会话 ID 移入目标项目")
    p_pick.add_argument("--src", required=True, help="源项目目录路径")
    p_pick.add_argument("--dst", required=True, help="目标项目根目录路径")
    p_pick.add_argument("--sessions", default=None, help="会话 ID 或前缀（逗号分隔）；省略则进入交互式勾选界面")
    p_pick.add_argument("--only", default=None, help="仅处理指定 harness（逗号分隔：codex,agy,wb）")
    p_pick.add_argument("--create-target", action="store_true", help="目标项目未注册时直接新建（默认交互询问）")
    p_pick.add_argument("--no-create-target", action="store_true", help="目标项目未注册时直接跳过，不询问")
    p_pick.add_argument("--target-name", default=None, help="新建目标项目时的自定义名称（默认末级文件夹名）")
    p_pick.add_argument("--apply", action="store_true", help="直接执行（省略时在交互确认后再决定）")
    p_pick.add_argument("--no-wait", action="store_true", help="若客户端运行中则直接中止而非轮询等待退出")
    p_pick.add_argument("--force-missing-dst", action="store_true", help="允许目标目录尚未在磁盘存在")
    p_pick.set_defaults(func=cmd_pick)

    p_rb = sub.add_parser("rollback", help="查看或回滚自动备份快照")
    p_rb.add_argument("snapshot", nargs="?", default=None, help="快照目录路径（省略则回滚最新一次）")
    p_rb.add_argument("--list", action="store_true", help="列出所有可用备份快照")
    p_rb.add_argument("--no-wait", action="store_true", help="若客户端运行中则直接中止")
    p_rb.set_defaults(func=cmd_rollback)

    return ap


def main() -> None:
    _configure_stdio()
    ap = build_parser()
    args = ap.parse_args()
    if not hasattr(args, "func"):
        ap.print_help()
        sys.exit(0)
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
