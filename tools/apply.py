#!/usr/bin/env python3
"""apply：在新机器上创建或更新 bots（设计稿 v2 第 7 节）。

执行顺序（设计稿 7.4）：
  preflight → create or update bots → write SOUL.md → verify each bot
  → print unresolved items

规则：
  - 新建：`orca bot create --offer --name <n> --purpose <p>`，不传 --agent，
    由接收端在卡片上自选。modelSuggestion 默认只打印；显式
    --use-model-suggestion 才附加 `--model`。
  - 已存在：按 bot id 匹配目标机目录，备份现有 SOUL.md 后写入仓库版本，
    校验 checksum。不改 agent、model、群、技能、memory。
  - 同名但内容不同时提示 owner 确认（--yes 跳过确认）。
  - 只写 ~/.orca/bots/<dir>/SOUL.md 与其备份文件，不改其他任何文件。

用法：
  python3 tools/apply.py [--dry-run] [--yes] [--use-model-suggestion]
"""

from __future__ import annotations

import argparse
import datetime
import difflib
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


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
    unresolved = []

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
            if not args.dry_run:
                proc = subprocess.run(cmd)
                if proc.returncode != 0:
                    unresolved.append(f"{name}: 创建命令失败（exit {proc.returncode}）")
                else:
                    unresolved.append(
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
            answer = input(f"确认覆盖 {name} 的 SOUL.md？[y/N] ").strip().lower()
            if answer != "y":
                print(f"[skip]   {name}: owner 未确认，跳过")
                unresolved.append(f"{name}: owner 未确认覆盖，SOUL 未更新")
                continue

        if args.dry_run:
            print(f"[dry-run] {name}: 此处将备份 {live_soul} 并写入仓库版本")
            continue

        # 7.3.3 备份 → 7.3.4 写入 → 7.3.5 校验 checksum。
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = live_soul.with_name(f"SOUL.md.bak-{stamp}")
        backup.write_text(live_text, encoding="utf-8")
        live_soul.write_text(repo_text, encoding="utf-8")
        if common.sha256_file(live_soul) == common.sha256_file(repo_soul):
            print(f"[done]   {name}: 已写入，checksum 一致；备份：{backup}")
        else:
            print(f"[error]  {name}: 写入后 checksum 不一致")
            unresolved.append(f"{name}: 写入后 checksum 不一致")
            backup.replace(live_soul)
            print(f"         已回滚，恢复原 SOUL.md")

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

    # ---------------------------------------------------------- unresolved items
    print()
    if unresolved:
        print(f"== 未解决事项（{len(unresolved)}）==")
        for item in unresolved:
            print(f"  - {item}")
        return 1
    print("== 未解决事项：无 ==")
    return 0


if __name__ == "__main__":
    sys.exit(main())
