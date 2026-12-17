#!/usr/bin/env python3
"""verify：只校验仓库承诺的内容（设计稿 v2 第 8 节）。

  静态层（--static 或默认包含）：
    schema、路径、禁止字段、密钥扫描          → PASS/FAIL
  运行层（默认，需要本机 Orca）：
    manifest 每个 name 是否在 `orca bot list` → PASS/FAIL
    目标机 SOUL.md 与仓库 checksum 是否一致    → PASS/FAIL
  可选 model 建议                              → 只提示 INFO

不校验：agent、model 实际生效值、群结构、技能、memory（设计稿 8.2）。
对 ~/.orca/bots/ 只读，绝不修改。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402


def static_checks(root: Path, manifest: dict) -> list[str]:
    """返回失败项列表（空 = PASS）。"""
    failures = []

    # 1) schema、路径、禁止字段。
    try:
        common.validate_manifest(manifest, root)
        print("静态 | schema/路径/禁止字段: PASS")
    except common.ValidationError as e:
        print("静态 | schema/路径/禁止字段: FAIL")
        failures.append(f"manifest 校验失败: {e}")

    # manifest ↔ bots/ 文件一致性：manifest 引用的每个 soul 必须存在（validate 已查）；
    # bots/ 下不被引用的 SOUL.md 视为孤儿，提示但不失败。
    referenced = {b["soul"] for b in manifest["bots"]}
    bots_dir = root / "bots"
    if bots_dir.is_dir():
        for soul in sorted(bots_dir.glob("*/SOUL.md")):
            rel = soul.relative_to(root).as_posix()
            if rel not in referenced:
                print(f"静态 | 孤儿文件（未在 manifest 引用，仅提示）: {rel}")

    # review 修复轮 8：soul 路径唯一（重复 = 两个 bot 指向同一 SOUL，直接 FAIL）。
    soul_owner = {}
    for b in manifest["bots"]:
        first = soul_owner.get(b["soul"])
        if first is not None:
            print(f"静态 | soul 路径重复: FAIL（{first} 与 {b['name']} 都指向 {b['soul']}）")
            failures.append(f"soul 路径重复：{first} 与 {b['name']} → {b['soul']}")
        else:
            soul_owner[b["soul"]] = b["name"]

    # review 修复轮 8（Tester 观察项）：name 与 soul 目录一致性——
    # name 经 slug 推导的目录应与 soul 一致（如 Chief → bots/chief/SOUL.md）。
    # 不一致不一定是错误（手工整理过目录），至少 WARN 提醒。
    for b in manifest["bots"]:
        expected = f"bots/{common.slug(b['name'])}/SOUL.md"
        if b["soul"] != expected:
            print(f"静态 | WARN: {b['name']} 的 soul {b['soul']!r} 与名称推导路径 "
                  f"{expected!r} 不一致（如非有意，请修正 manifest）")

    # 2) 密钥扫描（设计稿 5.3.6：明显即失败，疑似提示 owner 确认）。
    definite, suspicious = common.scan_secrets(root)
    if definite:
        print(f"静态 | 密钥扫描: FAIL（{len(definite)} 处明显密钥模式）")
        for item in definite:
            print(f"    {item}")
        failures.append(f"发现 {len(definite)} 处明显密钥模式")
    elif suspicious:
        print(f"静态 | 密钥扫描: PASS（{len(suspicious)} 处疑似内容，请 owner 人工确认）")
        for item in suspicious:
            print(f"    [warn] {item}")
    else:
        print("静态 | 密钥扫描: PASS")

    return failures


def live_checks(root: Path, manifest: dict) -> list[str]:
    """运行层校验。返回失败项列表。"""
    failures = []
    live = common.live_bots()
    live_by_name = {b["name"]: b for b in live}
    dirs_by_id, _ = common.bot_dirs_by_id()

    for bot in manifest["bots"]:
        name = bot["name"]
        repo_soul = root / bot["soul"]

        # Bot 存在性。
        info = live_by_name.get(name)
        if info is None:
            print(f"运行 | {name}: bot 不存在（FAIL）")
            failures.append(f"{name}: bot 不存在")
            continue

        # SOUL 一致性：按 bot id 匹配目标机当前目录。
        entry_dir = dirs_by_id.get(info["id"])
        if entry_dir is None:
            print(f"运行 | {name}: 按 id {info['id']} 未找到目录（FAIL）")
            failures.append(f"{name}: 现役目录未找到")
            continue
        live_soul = entry_dir / "SOUL.md"
        if not live_soul.is_file():
            print(f"运行 | {name}: {live_soul} 不存在（FAIL）")
            failures.append(f"{name}: 现役 SOUL.md 不存在")
            continue
        repo_sum = common.sha256_file(repo_soul)
        live_sum = common.sha256_file(live_soul)
        if repo_sum == live_sum:
            print(f"运行 | {name}: 存在，SOUL checksum 一致: PASS")
        else:
            print(f"运行 | {name}: 存在，SOUL checksum 不一致: FAIL")
            print(f"    仓库 {repo_soul} sha256={repo_sum[:16]}…")
            print(f"    现役 {live_soul} sha256={live_sum[:16]}…")
            failures.append(f"{name}: SOUL 与仓库不一致（先 export 回仓库或 apply 覆盖）")

        # 可选 model 建议：只提示。
        if "modelSuggestion" in bot:
            print(f"INFO  | {name}: modelSuggestion={bot['modelSuggestion']!r}（仅建议，不校验生效值）")

    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="校验仓库与（可选）本机 Orca 的一致性")
    parser.add_argument("--static", action="store_true",
                        help="只做仓库静态校验，不访问 Orca")
    args = parser.parse_args()

    root = common.repo_root()
    failures = []

    try:
        manifest = common.load_manifest(root)
    except common.ValidationError as e:
        print(f"静态 | manifest 读取/校验: FAIL\n  {e}")
        manifest = None
        failures.append(f"manifest 读取/校验失败: {e}")

    if manifest is not None:
        failures += static_checks(root, manifest)
        if not args.static:
            print()
            failures += live_checks(root, manifest)

    print()
    if failures:
        print(f"verify: FAIL（{len(failures)} 项）")
        for f in failures:
            print(f"  - {f}")
        return 1
    scope = "静态" if args.static else "静态+运行"
    print(f"verify: PASS（{scope}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
