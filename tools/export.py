#!/usr/bin/env python3
"""export：从现役机器生成或校对本仓库（设计稿 v2 第 6 节）。

输入：~/.orca/bots/、`orca bot list`、owner 可选提供的 purpose / model 建议。
输出：manifest.json 与 bots/<name>/SOUL.md。

- 只按 bot id 匹配现役目录，不按目录名（设计稿 6.2.2）。
- 不在 `bot list` 的旧目录跳过并输出原因（6.2.3）。
- 只导出 SOUL.md 与可选 avatar；purpose 默认从 SOUL.md 生成（6.2.5）。
- 生成后立即跑 schema、路径、禁止字段、密钥扫描（6.2.8）。
- 输出 diff 等待 owner 审核；不自动 commit，不自动 push（6.2.9）。
- 绝不写 ~/.orca/bots/ 下的任何文件。

用法：
  python3 tools/export.py [--purpose 名字='一句话'] [--model 名字=model-id]...
"""

from __future__ import annotations

import argparse
import difflib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def parse_overrides(values: list[str]) -> dict[str, str]:
    """解析 NAME=value 形式的覆盖参数。"""
    out = {}
    for item in values or []:
        name, sep, value = item.partition("=")
        if not sep or not name or not value:
            sys.exit(f"参数格式应为 名字=值：{item!r}")
        out[name] = value
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="从现役机器导出 Orca bots 配置到本仓库")
    parser.add_argument("--purpose", action="append", default=[], metavar="NAME=句子",
                        help="覆盖某个 bot 的 purpose（默认从 SOUL.md 第一句生成）")
    parser.add_argument("--model", action="append", default=[], metavar="NAME=model-id",
                        help="为某个 bot 写入 modelSuggestion（不给则沿用现有 manifest 中的值）")
    args = parser.parse_args()

    purposes = parse_overrides(args.purpose)
    models = parse_overrides(args.model)

    root = common.repo_root()
    live = common.live_bots()

    dirs_by_id, skipped = common.bot_dirs_by_id()
    live_ids = {b["id"] for b in live}
    # 设计稿 6.2.3：跳过不在 bot list 的旧目录，并输出跳过原因。
    for bot_id, entry_dir in sorted(dirs_by_id.items(), key=lambda kv: kv[1].name):
        if bot_id not in live_ids:
            skipped.append(f"{entry_dir.name}/：id {bot_id} 不在 `orca bot list`（旧目录），跳过")
    for reason in skipped:
        print(f"[skip] {reason}")

    # 现有 manifest（可能不存在）：用于沿用 modelSuggestion 与检测漂移。
    old_manifest = {}
    manifest_path = root / "manifest.json"
    if manifest_path.is_file():
        try:
            old_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print("[warn] 现有 manifest.json 无法解析，将整体重建")
        old_by_name = {b["name"]: b for b in old_manifest.get("bots", [])}
    else:
        old_by_name = {}

    bots = []
    souls = {}  # name -> 现役 SOUL.md 全文
    for bot in live:
        name = bot["name"]
        entry_dir = dirs_by_id.get(bot["id"])
        if entry_dir is None:
            print(f"[skip] {name}：按 id {bot['id']} 未找到现役目录，跳过")
            continue

        soul_path = entry_dir / "SOUL.md"
        if not soul_path.is_file():
            print(f"[skip] {name}：{soul_path} 不存在，跳过")
            continue
        soul_text = soul_path.read_text(encoding="utf-8")
        souls[name] = soul_text

        # purpose：owner 覆盖 > 现有 manifest? 不——按设计稿 6.2.5，从 SOUL.md 生成；
        # owner 显式给定的优先。
        if name in purposes:
            purpose = purposes[name]
        else:
            purpose = common.derive_purpose(soul_text, name)
        if not common.is_purpose_one_line(purpose):
            sys.exit(f"{name}: purpose 必须是一行非空文本：{purpose!r}")

        entry = {
            "name": name,
            "purpose": purpose,
            "soul": f"bots/{common.slug(name)}/SOUL.md",
        }

        # avatar（可选，6.2.4）。
        bot_json = entry_dir / "bot.json"
        try:
            meta = json.loads(bot_json.read_text(encoding="utf-8"))
            avatar = meta.get("avatar")
            if avatar:
                entry["avatar"] = avatar
        except (OSError, json.JSONDecodeError):
            print(f"[warn] {name}: bot.json 读取失败，未导出 avatar")

        # modelSuggestion（6.2.6）：owner 本次提供 > 沿用现有 manifest。
        if name in models:
            entry["modelSuggestion"] = models[name]
        elif name in old_by_name and isinstance(old_by_name[name].get("modelSuggestion"), str):
            entry["modelSuggestion"] = old_by_name[name]["modelSuggestion"]

        bots.append(entry)

    if not bots:
        sys.exit("没有可导出的现役 bot，未生成 manifest")

    # review 修复轮 3：slug 碰撞校验——不同 bot 名映射到同一目录时拒绝导出，
    # 不允许互相覆盖 SOUL。
    soul_owner = {}
    for entry in bots:
        first = soul_owner.get(entry["soul"])
        if first is not None:
            sys.exit(f"slug 碰撞：bot {first!r} 与 {entry['name']!r} 都映射到 "
                     f"{entry['soul']}；请先在 Orca 侧解决重名（bot 名需唯一）再导出")
        soul_owner[entry["soul"]] = entry["name"]

    manifest = {
        "$schema": "./schema/manifest-v1.schema.json",
        "version": 1,
        "name": old_manifest.get("name", "cam-orca-bots"),
        "bots": bots,
    }

    # 写 bots/<name>/SOUL.md（记录 diff）。
    diffs = []
    for entry in bots:
        target = root / entry["soul"]
        target.parent.mkdir(parents=True, exist_ok=True)
        new_text = souls[entry["name"]]
        old_text = target.read_text(encoding="utf-8") if target.is_file() else ""
        if new_text != old_text:
            diffs.append((entry["soul"], old_text, new_text))
            target.write_text(new_text, encoding="utf-8")
            print(f"[write] {entry['soul']}")
        else:
            print(f"[ok]    {entry['soul']} 无变化")

    # 写 manifest.json。
    new_manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    old_manifest_text = manifest_path.read_text(encoding="utf-8") if manifest_path.is_file() else ""
    if new_manifest_text != old_manifest_text:
        diffs.append(("manifest.json", old_manifest_text, new_manifest_text))
        manifest_path.write_text(new_manifest_text, encoding="utf-8")
        print("[write] manifest.json")
    else:
        print("[ok]    manifest.json 无变化")

    # 6.2.8：生成后立即校验（schema、路径、禁止字段、密钥扫描）。
    print()
    print("== 校验（设计稿 6.2.8）==")
    try:
        common.validate_manifest(manifest, root)
        print("schema / 路径 / 禁止字段：PASS")
    except common.ValidationError as e:
        print(f"schema / 路径 / 禁止字段：FAIL\n  {e}")
        print("已写入的文件保留，请修复后重跑 export。")
        return 1

    definite, suspicious = common.scan_secrets(root)
    if definite:
        print(f"密钥扫描：FAIL（{len(definite)} 处明显密钥模式）")
        for item in definite:
            print(f"  {item}")
        return 1
    if suspicious:
        print(f"密钥扫描：PASS，但发现 {len(suspicious)} 处疑似内容，请 owner 人工确认：")
        for item in suspicious:
            print(f"  [warn] {item}")
    else:
        print("密钥扫描：PASS")

    # 6.2.9：输出 diff，等待 owner 审核。
    print()
    print("== diff（共 %d 个文件变化，未 commit，未 push）==" % len(diffs))
    for rel, old, new in diffs:
        print(f"--- {rel} 变化摘要 ---")
        lines = list(difflib.unified_diff(
            old.splitlines(), new.splitlines(), lineterm="",
            fromfile=f"a/{rel}", tofile=f"b/{rel}", n=1))
        for line in lines[:40]:
            print(line)
        if len(lines) > 40:
            print(f"  ...（共 {len(lines)} 行，省略）")
    if not diffs:
        print("仓库与现役机器一致，无变化。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
