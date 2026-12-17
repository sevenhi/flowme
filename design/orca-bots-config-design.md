# flowme 重构设计 v2：个人 Orca Bots 配置仓库

## 版本与状态

- **版本**：v2
- **日期**：2026-12-17
- **状态**：设计稿，不实施、不 apply、不改其他文件
- **v1 变更**：见文末「v1 → v2 变更清单」

## 1. 结论摘要

把 `flowme` 重定位为个人 Orca bots 配置仓库，但保持极小配置面：

- 仓库只管理每个 bot 的 **名称、purpose、SOUL.md**，可选保留 **avatar** 和 **model 建议**。
- 不管理 agent、群结构、技能来源、memory、automations、connectors、magpie、全局 CLAUDE.md。
- 仓库根就是 `flowme/`，不再让 `main/` 充当仓库根。
- 主方案是 `manifest.json + export/apply/verify`。
- Orca 的 **From a link** 只作为可选的一次性辅助引导通道，不作为版本管理真源。

核心目标是：在一台新机器上，用最小、稳定、可校验的配置复现 bot 的角色提示；机器差异交给接收端自选。

## 2. 范围

### 2.1 纳入范围

| 对象 | 说明 |
|---|---|
| Bot 名称 | Orca bot 的显示名，apply/verify 的键。 |
| Purpose | `orca bot create --purpose` 的一句话说明。 |
| SOUL.md | 每个 bot 的角色提示词，仓库唯一真源。 |
| Avatar | 可选。仅保存显示偏好，不影响能力。 |
| Model 建议 | 可选。只是提示，接收端可自选，不作为强制配置。 |
| 设计文档 | 本文档及其后续版本。 |

### 2.2 明确排除

| 对象 | 原因 |
|---|---|
| Agent 信息 | 各机器 agent 组合可不同；接收端创建时自选。 |
| 群结构 | 各机器独立维护，不进仓库。 |
| 技能来源 | 各机器独立维护；仓库不再携带技能目录。 |
| MEMORY.md / memory/ | 个人记忆是机器级、时间敏感内容，不迁移。 |
| automations / connectors | 账号态和授权态，不能安全复现。 |
| magpie / gateway / token | 机器级私有配置，禁止入库。 |
| 全局 CLAUDE.md | 用户全局规则，不属于本仓库。 |

## 3. 现状与目标

### 3.1 当前问题

- 现役仓库根在 `flowme/main/`，而 `flowme/design/` 在仓库外。
- v1 设计把 agent、群、技能、memory 都放进仓库，范围偏大。
- v1 使用 HTML，与本次确认的仓库内文档格式不一致。

### 3.2 目标

- `flowme/` 直接作为 git 仓库根。
- `main/` 内容上移到仓库根。
- `design/` 收进仓库。
- 配置面收敛到 manifest + 每 bot 一个 SOUL 文件。

## 4. 仓库结构

目标结构：

```text
flowme/
├── README.md
├── manifest.json
├── schema/
│   └── manifest-v1.schema.json
├── bots/
│   ├── chief/
│   │   └── SOUL.md
│   ├── office/
│   │   └── SOUL.md
│   ├── architect/
│   │   └── SOUL.md
│   ├── developer/
│   │   └── SOUL.md
│   ├── tester/
│   │   └── SOUL.md
│   ├── reviewer/
│   │   └── SOUL.md
│   └── security/
│       └── SOUL.md
├── tools/
│   ├── export.py
│   ├── apply.py
│   ├── verify.py
│   └── common.py
├── design/
│   └── orca-bots-config-design.md
└── archive/
    └── flowme-v1/          # 可选只读归档
        ├── SKILL.md
        ├── roles/
        └── playbooks/
```

说明：

- `bots/<name>/SOUL.md` 是唯一被 manifest 引用的配置文件。
- `schema/manifest-v1.schema.json` 用于严格校验 manifest。
- `tools/` 只做导出、应用、校验，不安装依赖、不改机器配置。
- `archive/flowme-v1/` 可选保留旧流程技能来源；更保守做法是迁移完成后删除，由 git 历史承载来源。

## 5. Manifest 设计

### 5.1 示例

```json
{
  "$schema": "./schema/manifest-v1.schema.json",
  "version": 1,
  "name": "cam-orca-bots",
  "bots": [
    {
      "name": "Chief",
      "purpose": "接收任务、拆解工作、协调团队并交付结果",
      "soul": "bots/chief/SOUL.md",
      "avatar": "mascot:R3",
      "modelSuggestion": "optional-model-id"
    }
  ]
}
```

### 5.2 字段规则

| 字段 | 必填 | 说明 |
|---|---:|---|
| `name` | 是 | Bot 名称，唯一。 |
| `purpose` | 是 | 一句话说明，供 `orca bot create --purpose` 使用。 |
| `soul` | 是 | 指向仓库内 SOUL.md 的相对路径。 |
| `avatar` | 否 | 可选显示偏好。 |
| `modelSuggestion` | 否 | 仅提示接收端可参考，不自动强制。 |

禁止字段：

- `agent`
- `id`
- `folder`
- `groups`
- `skills`
- `memory`
- `secrets`
- 任何 token、bearer、api key、private key

### 5.3 校验规则

1. `name` 唯一且非空。
2. `soul` 必须是仓库内相对路径，禁止 `../`、绝对路径、符号链接逃逸。
3. `purpose` 必须是一行、非空、适合 CLI 参数。
4. `modelSuggestion` 只允许字符串；缺失时不生成任何模型参数。
5. manifest 中出现禁止字段直接失败。
6. 全仓库密钥扫描；发现明显密钥模式立即失败，疑似内容提示 owner 人工确认。

## 6. Export

`export` 从现役机器生成或校对仓库，不做完整备份。

### 6.1 输入

- `~/.orca/bots/`
- `orca bot list`
- owner 提供的可选 model 建议

### 6.2 步骤

1. 运行 `orca bot list`，获得现役 bot 名称和 id。
2. 遍历 `~/.orca/bots/*/bot.json`，用 **bot id** 匹配现役目录。
3. 跳过不在 `bot list` 的旧目录，并输出跳过原因。
4. 从现役目录读取：
   - `SOUL.md`
   - `bot.json` 中的 `avatar`（可选）
5. 从 SOUL.md 或 owner 确认内容生成 `purpose`。
6. 若 owner 提供 model 建议，写入 `modelSuggestion`；否则省略。
7. 生成 manifest 与 `bots/<name>/SOUL.md`。
8. 运行 schema、路径、禁止字段、密钥扫描。
9. 输出 diff，等待 owner 审核；不自动 commit，不自动 push。

### 6.3 不导出的内容

- agent
- 群结构
- 技能
- memory
- automations
- connectors
- 任何凭证

## 7. Apply

`apply` 在新机器上创建或更新 bots。

### 7.1 预检

1. 目标 Orca 可用。
2. `orca bot create`、`orca bot set`、`orca bot list` 可用。
3. manifest 校验通过。
4. 同名 bot 处理策略明确：
   - 不存在：创建
   - 存在：更新 SOUL，必要时提示 owner 确认

### 7.2 新建 bot

默认生成：

```bash
orca bot create --offer \
  --name 'Chief' \
  --purpose '接收任务、拆解工作、协调团队并交付结果'
```

不传 `--agent`，由接收端在卡片上自选。

`modelSuggestion` 默认只打印，不传参数；若显式使用 `--use-model-suggestion`，才传：

```bash
orca bot create --offer \
  --name 'Chief' \
  --purpose '接收任务、拆解工作、协调团队并交付结果' \
  --model '<modelSuggestion>'
```

### 7.3 已存在 bot

1. 用 `orca bot list` 确认名称存在。
2. 用 bot id 匹配目标机当前目录。
3. 备份现有 SOUL.md。
4. 写入仓库版本 SOUL.md。
5. 校验 checksum。
6. 不改 agent、model、群、技能、memory。

### 7.4 执行顺序

```text
preflight
  → create or update bots
  → write SOUL.md
  → verify each bot
  → print unresolved items
```

## 8. Verify

`verify` 只校验仓库承诺的内容。

### 8.1 校验项

| 层 | 检查 | 结果 |
|---|---|---|
| 静态 | schema、路径、禁止字段、密钥 | PASS/FAIL |
| Bot 存在 | `orca bot list` 是否包含 manifest 中每个名称 | PASS/FAIL |
| SOUL 一致 | 目标机 SOUL.md 与仓库 checksum 一致 | PASS/FAIL |
| 可选 model 建议 | 只提示，不强制校验生效 model | INFO |

### 8.2 不校验项

- agent
- model 实际生效值
- 群结构
- 技能
- memory

这些不在仓库范围内，若需要检查，由各机器另行维护本地脚本或人工确认。

## 9. From a link 辅助通道

Orca 的 **From a link** 是内置 bot 分享能力：

- 现役机器可 Share bot
- 可选打包 SOUL.md、memory、skills、automations
- 自动密钥扫描
- 发布到 Orca Cloud 得到 `https://app.orca.dev/bots/share/...`
- 接收端粘贴链接创建 bot
- agent/model 由接收端自选

### 9.1 定位

只作为可选的一次性辅助引导通道，适合：

- 第一次快速搬某个 bot
- manifest/apply 尚未落地时的应急引导
- 给新机器一个可点击的起点

不作为主方案，原因：

- 一个 bot 一条链接
- 链接会过期
- 依赖 Orca Cloud 登录
- 无版本管理
- 不能承载 drift 检测

主方案仍是 `manifest + apply`。

## 10. roles / playbooks 融合

旧 flowme 的角色与流程能力不再作为独立技能保留。

融合原则：

- 必须长期生效的行为写进对应 bot 的 SOUL.md。
- 不再引入共享技能文件。
- 不再维护宿主适配表。

### 10.1 融合去向

| 原 flowme 内容 | 去向 |
|---|---|
| Chief 的成本纪律、brief 结构、修复轮次上限 | Chief SOUL.md |
| scout 的压缩上下文、design 的数据形状与影响面 | Architect SOUL.md |
| code 的唯一可写边界、Files Changed / Verification 汇报 | Developer SOUL.md |
| 独立验证、实现者自述不算通过 | Tester SOUL.md |
| blast-radius、阻塞/建议/疑问分组 | Reviewer SOUL.md |
| 安全表面、真实概率与代价、未验证不推断为安全 | Security SOUL.md |
| doc 的事实/判断分离、结构先行 | Office SOUL.md |

### 10.2 丢弃内容

- `hosts.md`
- 独立 `roles/` 文件
- `playbooks/` 作为流程路由层
- codegraph 可选加速

## 11. 仓库根迁移

当前：

```text
flowme/
├── main/      # 现在的 git 仓库根
└── design/    # 仓库外
```

目标：

```text
flowme/        # git 仓库根
├── ...
└── design/
```

建议迁移步骤：

1. 备份当前仓库。
2. 将 `main/.git` 移到 `flowme/.git`。
3. 将 `main/` 下被跟踪内容上移到 `flowme/`。
4. 将 `design/` 移入仓库内。
5. 运行 `git status`，确认无意外丢失。
6. 更新 README 中的路径说明。
7. 提交迁移。

## 12. 迭代流程

```text
改 manifest / SOUL
  → verify --static
  → owner 审核
  → git commit
  → apply
  → verify
```

漂移处理：

- Orca 侧手改 SOUL 后，先 export 回仓库，再提交。
- 仓库更新后 apply 覆盖目标机 SOUL。
- 不自动删除 bot，不自动改群，不自动改 agent。

## 13. 安全与风险

| 风险 | 缓解 |
|---|---|
| 误把密钥入库 | schema 禁止字段 + 密钥扫描 |
| 误匹配旧目录 | export/verify 只按 bot id 匹配现役目录 |
| SOUL 覆盖丢失手改 | apply 前备份，diff 提示 |
| From a link 过期 | 仅一次性使用，不作为长期真源 |
| model 建议失效 | 仅提示，不强制 |

## 14. v1 → v2 变更清单

1. 移除 agent、群结构、技能来源、memory。
2. model 从必填真源改为可选建议。
3. 仓库内文档统一 md，删除 HTML 设计稿。
4. `flowme/` 直接作为 git 仓库根，`main/` 内容上移。
5. `design/` 收进仓库。
6. 新增 From a link 作为可选一次性辅助通道。
7. export/apply/verify 只处理名称、purpose、SOUL、可选 avatar、可选 model 建议。
8. 原 flowme 融合方案不再依赖共享技能，全部写进各 bot SOUL.md。

## 15. 验收标准

- `flowme/` 是 git 仓库根。
- manifest 通过 schema 与密钥扫描。
- 每个 bot 有唯一名称、purpose、SOUL.md。
- 新机器可按 manifest 创建 bot，并写入正确 SOUL.md。
- verify 能核对 bot 存在性与 SOUL checksum。
- 不包含 agent、群、技能、memory、automations、connectors、任何密钥。
