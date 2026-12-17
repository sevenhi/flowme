#!/usr/bin/env python3
"""apply：在新机器上创建或更新 bots（设计稿 v2 第 7 节）。

执行顺序（设计稿 7.4）：
  preflight → create or update bots → write SOUL.md → verify each bot
  → print unresolved / pending items

规则：
  - 新建：`orca bot create --offer --name <n> --purpose <p>`，不传 --agent，
    由接收端在卡片上自选。modelSuggestion 默认只打印；显式
    --use-model-suggestion 才附加 `--model`。
  - 已存在：按 bot id 匹配目标机目录，备份现有 SOUL.md 后写入仓库版本，
    校验 checksum。不改 agent、model、群、技能、memory。
  - 同名但内容不同时提示 owner 确认（--yes 跳过确认；stdin 非交互/EOF
    视为未确认）。
  - 写入为原子操作：同目录临时文件 + fsync + os.replace；单个 bot 的任何
    异常都收敛为 unresolved item，不中断整轮。
  - 备份策略：每个 bot 保留最近 3 份 SOUL.md.bak-<stamp>，成功写入后清理
    更旧的（回滚窗口够用，避免无限累积）。
  - 只写 ~/.orca/bots/<dir>/SOUL.md 与其备份文件，不改其他任何文件。

用法：
  python3 tools/apply.py [--dry-run] [--yes] [--use-model-suggestion]

退出码：0 = 全部就绪；2 = 存在 pending（已发起等待 owner，无失败）；
1 = 存在 unresolved（失败或未完成且需处理）。
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

BACKUP_KEEP = 3  # 每个 bot 保留的 SOUL.md.bak-* 份数


def _atomic_write(path: Path, text: str) -> None:
    """同目录临时文件 + fsync + os.replace 原子替换（review 修复轮 1）。"""
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _prune_backups(entry_dir: Path) -> int:
    """删除超出保留份数的旧备份，返回删除数。文件名按时间戳排序。"""
    backups = sorted(entry_dir.glob("SOUL.md.bak-*"))
    removed = 0
    for old in backups[:-BACKUP_KEEP] if len(backups) > BACKUP_KEEP else []:
        try:
            old.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def main() -> int:
    parser = argparse.ArgumentParser(description="按 manifest 在本机创建或更新 Orca bots")
    parser.add_argument("--dry-run", action="store_true",
                        help="只打印将执行的动作，不写任何文件、不运行创建命令")
    parser.add_argument("--yes", action="store_true",
                        help="更新已有 bot 的 SOUL 前不再逐个确认")
    parser.add_argument("--use-model-suggestion", action="store_true",
                        help="创建时把 modelSuggestion 作为 --model 传入（默认只打印）")
    args = parser.parse_args()

    root = common.repo_root()
    unresolved = []  # 失败或需 owner 处理才能推进的事项
    pending = []     # 已发起、等待 owner/环境推进的事项（如创建卡片待接受）

    # ------------------------------------------------------------------ preflight
    print("== preflight（设计稿 7.1）==")
    try:
        live = common.live_bots()
        print(f"目标 Orca 可用，`{common.orca_command()} bot list` 正常（{len(live)} 个 bot）")
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"preflight FAIL：目标 Orca 不可用：{e}")
        return 1

    try:
        manifest = common.load_manifest(root)
        print("manifest 校验：PASS")
    except common.ValidationError as e:
        print(f"preflight FAIL：manifest 校验未通过：\n  {e}")
        return 1

    live_by_name = {b["name"]: b for b in live}
    dirs_by_id, _ = common.bot_dirs_by_id()

    # ------------------------------------------------------ create or update bots
    print()
    print("== create / update（设计稿 7.2 / 7.3）==")

    for bot in manifest["bots"]:
        name = bot["name"]
        backup = None  # 本轮已生成的备份路径，异常时打印，方便 owner 找回
        try:
            repo_soul = root / bot["soul"]

            if name not in live_by_name:
                # 7.2 新建：--offer 出卡片，owner 确认后才真正创建。
                cmd = [common.orca_command(), "bot", "create", "--offer",
                       "--name", name, "--purpose", bot["purpose"]]
                model_note = None
                if "modelSuggestion" in bot:
                    if args.use_model_suggestion:
                        cmd += ["--model", bot["modelSuggestion"]]
                    else:
                        model_note = f"（modelSuggestion 仅提示：{bot['modelSuggestion']}）"
                print(f"[create] {name} 不存在，将提议创建：")
                print(f"  {common.shell_join(cmd)}" + (f" {model_note}" if model_note else ""))
                if args.dry_run:
                    pending.append(f"{name}: 待创建（dry-run，仅打印命令）")
                else:
                    proc = subprocess.run(cmd)
                    if proc.returncode != 0:
                        unresolved.append(f"{name}: 创建命令失败（exit {proc.returncode}）")
                    else:
                        pending.append(
                            f"{name}: 已发出创建卡片；owner 接受创建后重跑 apply 写入 SOUL，"
                            "再跑 verify 确认")
                continue

            # 7.3 已存在：按 bot id 匹配目录。
            info = live_by_name[name]
            entry_dir = dirs_by_id.get(info["id"])
            if entry_dir is None:
                print(f"[error]  {name}: 按 id {info['id']} 未找到现役目录，跳过")
                unresolved.append(f"{name}: 现役目录未找到")
                continue

            live_soul = entry_dir / "SOUL.md"
            if not live_soul.is_file():
                print(f"[error]  {name}: {live_soul} 不存在，跳过")
                unresolved.append(f"{name}: 现役 SOUL.md 不存在")
                continue

            live_text = live_soul.read_text(encoding="utf-8")
            repo_text = repo_soul.read_text(encoding="utf-8")
            if live_text == repo_text:
                print(f"[ok]     {name}: SOUL 已一致，无需更新")
                continue

            print(f"[update] {name}: SOUL 不一致，将写入仓库版本（agent/model/群/技能/memory 不动）")
            diff_lines = list(difflib.unified_diff(
                live_text.splitlines(), repo_text.splitlines(), lineterm="",
                fromfile=f"现役 {live_soul}", tofile=f"仓库 {bot['soul']}", n=1))
            for line in diff_lines[:30]:
                print(f"    {line}")
            if len(diff_lines) > 30:
                print(f"    ...（共 {len(diff_lines)} 行）")

            if not args.yes and not args.dry_run:
                # review 修复轮 6：stdin 非交互（管道/EOF）按未确认处理，不崩溃。
                try:
                    answer = input(f"确认覆盖 {name} 的 SOUL.md？[y/N] ").strip().lower()
                except EOFError:
                    answer = ""
                if answer != "y":
                    print(f"[skip]   {name}: owner 未确认，跳过")
                    unresolved.append(f"{name}: owner 未确认覆盖，SOUL 未更新")
                    continue

            if args.dry_run:
                print(f"[dry-run] {name}: 此处将备份 {live_soul} 并原子写入仓库版本")
                continue

            # 7.3.3 备份 → 7.3.4 原子写入 → 7.3.5 校验 checksum。
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = live_soul.with_name(f"SOUL.md.bak-{stamp}")
            _atomic_write(backup, live_text)
            _atomic_write(live_soul, repo_text)
            if common.sha256_file(live_soul) == common.sha256_file(repo_soul):
                removed = _prune_backups(entry_dir)
                print(f"[done]   {name}: 已写入，checksum 一致；备份：{backup}"
                      + (f"；清理旧备份 {removed} 份" if removed else ""))
            else:
                print(f"[error]  {name}: 写入后 checksum 不一致")
                unresolved.append(f"{name}: 写入后 checksum 不一致")
                _atomic_write(live_soul, live_text)
                print(f"         已回滚，恢复原 SOUL.md；备份：{backup}")

        except Exception as e:  # noqa: BLE001
            # review 修复轮 1：单 bot 异常收敛为 unresolved，不中断整轮；
            # 已生成的备份路径必须打印，方便 owner 找回。
            msg = f"{name}: 处理异常：{type(e).__name__}: {e}"
            if backup is not None and backup.exists():
                msg += f"；原内容备份在：{backup}"
            print(f"[error]  {msg}")
            unresolved.append(msg)

    # ------------------------------------------------------------- verify each bot
    print()
    print("== verify each（设计稿 7.4）==")
    for bot in manifest["bots"]:
        name = bot["name"]
        if name not in live_by_name:
            print(f"PENDING | {name}: 尚未创建（等待 owner 接受卡片）")
            continue
        entry_dir = dirs_by_id.get(live_by_name[name]["id"])
        if entry_dir is None:
            print(f"FAIL | {name}: 现役目录未找到")
            continue
        live_soul = entry_dir / "SOUL.md"
        if not live_soul.is_file():
            print(f"FAIL | {name}: 现役 SOUL.md 不存在")
            continue
        ok = common.sha256_file(live_soul) == common.sha256_file(root / bot["soul"])
        print(f"{'PASS' if ok else 'FAIL'} | {name}: SOUL checksum "
              f"{'一致' if ok else '不一致'}")

    # ---------------------------------------------- unresolved / pending summary
    # review 修复轮 7：pending 单独汇总，退出码可区分。
    print()
    exit_code = 0
    if unresolved:
        print(f"== 未解决事项（{len(unresolved)}）==")
        for item in unresolved:
            print(f"  - {item}")
        exit_code = 1
    else:
        print("== 未解决事项：无 ==")
    if pending:
        print(f"== pending（{len(pending)}，已发起等待 owner）==")
        for item in pending:
            print(f"  - {item}")
        if exit_code == 0:
            exit_code = 2
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
