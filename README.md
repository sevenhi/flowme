# flowme

个人 Orca bots 配置仓库（v2）。只管理每个 bot 的**名称、purpose、SOUL.md**，可选保留 **avatar** 和 **model 建议**；在一台新机器上用最小、稳定、可校验的配置复现 bot 的角色提示，机器差异交给接收端自选。

设计真源：[design/orca-bots-config-design.md](design/orca-bots-config-design.md)（v2，2026-12-17）。

## 仓库结构

```
flowme/                      # 本目录就是 git 仓库根
├── README.md
├── manifest.json            # bots 清单（唯一被工具消费的入口）
├── schema/
│   └── manifest-v1.schema.json
├── bots/<name>/SOUL.md      # 每个 bot 的角色提示词，仓库唯一真源
├── tools/
│   ├── common.py            # 共用校验库（schema/路径/禁止字段/密钥扫描）
│   ├── export.py            # 现役机器 → 仓库
│   ├── apply.py             # 仓库 → 新机器
│   └── verify.py            # 校验（--static 仅仓库；默认含本机 Orca）
├── design/                  # 设计文档
└── archive/flowme-v1/       # 旧 flowme 技能只读归档（不再使用）
```

## 范围

管理：bot 名称、purpose、SOUL.md、可选 avatar、可选 model 建议。

明确不管理（禁止入库）：agent、群结构、技能来源、MEMORY.md/memory、automations、connectors、magpie/gateway/token、全局 CLAUDE.md、任何密钥。

## 使用

```bash
# 现役机器：导出 / 校对仓库（只读 ~/.orca/bots/，输出 diff，不自动 commit）
python3 tools/export.py [--purpose 名字=句子] [--model 名字=model-id]

# 校验仓库（schema、路径、禁止字段、密钥扫描）
python3 tools/verify.py --static

# 新机器：创建或更新 bots（先看动作，确认后再执行）
python3 tools/apply.py --dry-run
python3 tools/apply.py [--yes] [--use-model-suggestion]

# 应用后核对 bot 存在性与 SOUL checksum
python3 tools/verify.py
```

注意：export 按「先写文件、后跑校验」的顺序执行（设计取舍，保证写入内容就是被扫描的内容）。若校验或密钥扫描 FAIL，文件已经落盘但**未 commit**，需手动清理：`git checkout -- <file>` 恢复，新文件用 `rm` 删除，或整体 `git clean`。

apply 退出码：`0` 全部就绪；`2` 存在 pending（已发起、等待 owner 接受卡片，无失败）；`1` 存在 unresolved（失败或需处理）。更新已有 bot 的 SOUL 前会备份为 `SOUL.md.bak-<时间戳>`（每 bot 保留最近 3 份），写入为原子替换。

工具只依赖 Python 标准库；机器上装有 `jsonschema` 时会优先用它做严格 schema 校验。工具不安装依赖、不改机器配置、绝不写 `~/.orca/bots/` 之外的现役文件（apply 只写 SOUL.md 及其备份）。

## 迭代流程

```
改 manifest / SOUL → verify --static → owner 审核 → git commit → apply → verify
```

漂移处理：

- Orca 侧手改 SOUL 后，先 `export` 回仓库，再提交。
- 仓库更新后 `apply` 覆盖目标机 SOUL。
- 不自动删除 bot，不自动改群，不自动改 agent。

## export / verify 的目录匹配规则

现役目录一律按 **bot id**（`~/.orca/bots/*/bot.json` 的 `id`）与 `orca bot list` 匹配，不按目录名——本机就存在 `chief/`（旧 Chief）与 `chief-2/`（现役 Chief）这类名字错位。不在 `bot list` 的旧目录会被跳过并打印原因。

## v1 归档说明

v1 的流程技能（SKILL.md、roles/、playbooks/）按设计稿 §10 融合进各 bot 的 SOUL.md 后，以只读形式保留在 `archive/flowme-v1/`；`hosts.md` 宿主适配表已丢弃（§10.2），由 git 历史承载来源。

## License

MIT
