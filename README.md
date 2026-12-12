# flowme

宿主无关的标准开发流程技能（Agent Skill）。一个纯 Markdown 的流程层：任务分类 → playbook → 角色执行 → 带证据等级的汇报。在哪个 agent CLI 里都能跑，不依赖任何特定工具、不依赖任何预定义 agent。

灵感来自 [pstack](https://github.com/backnotprop/pstack) 的模式：技能只管「流程、角色 brief、验收标准」，派发机制靠宿主适配表声明，宿主不支持就降级为「通用子代理 + 开工先读角色文件」，连子代理都没有就在本会话顺序执行。

## 设计要点

- **单一真源**：四个角色（scout / design / code / review）只定义在 `roles/*.md`，任何宿主侧不维护副本。
- **kickoff 行**：所有派发 brief 以「先完整阅读 `roles/<role>.md` 再执行」开头，子代理通用。
- **降级链**：有子代理机制 → 按 `hosts.md` 派发；没有或失败 → 本会话顺序执行（各阶段先读角色文件、严守角色权限）；判断不了 → 直接本会话模式，不猜工具名。
- **权限边界靠正文约束**：scout / design / review 只读，code 是唯一可写角色——不依赖宿主的配置机制强制。
- **证据阶梯**：每条结论标注 1（你判断）→ 5（真实环境复现）的证据等级，不标等级的证据等于没证据。
- **不 pin 模型**：角色继承会话模型，换路由组/供应商零改动。

## 结构

```
flowme/
├── SKILL.md       # 入口：任务分类路由 + 非协商条款 + 证据阶梯 + brief 标准结构 + 派发降级链
├── hosts.md       # 宿主适配表（Claude Code / codex / opencode / pi / 其他）
├── roles/
│   ├── scout.md   # 只读侦查，压缩上下文交给后续角色
│   ├── design.md  # 只读方案设计，点名数据形状
│   ├── code.md    # 唯一可写角色，实现 + 测试
│   └── review.md  # 只读审查，重点 blast-radius
└── playbooks/
    ├── feature.md         # 新功能 / 行为变更
    ├── bugfix.md          # 复现 → 二分根因 → 最小修复 → 回归
    ├── refactor.md        # 行为不变的结构调整，先钉契约基线
    ├── investigation.md   # 只读排查 / 调研
    ├── review.md          # 已有 diff / 分支 / PR 的审查
    ├── troubleshoot.md    # 系统/环境排障：只读定位 → 根因 → 修复或建议
    ├── design.md          # 只读方案 / 架构 / 规划
    ├── doc.md             # 文档 / 报告 / runbook 整理
    ├── security.md        # 安全审查（只读）
    └── pause-resume.md    # 长任务暂停 / 交班 / 恢复
```

## 安装

```bash
npx skills add sevenhi/flowme
```

或手动克隆到任意 Agent Skills 发现路径：

```bash
git clone https://github.com/sevenhi/flowme.git ~/.agents/skills/flowme
```

`~/.agents/skills/` 是 [Agent Skills](https://agentskills.io/) 的标准用户级位置，Claude Code、Codex、OpenCode、Pi 等都会扫描它；放到各宿主自己的 skills 目录（如 `~/.claude/skills/`、`~/.codex/skills/`）同样有效。

## 使用

```
/flowme <任务描述>
```

技能会按任务特征选 playbook，复述目标与最小改动后开工。例如：

```
/flowme 修复 obrain 里搜索结果分页在第 0 页会重复的 bug
/flowme 调查这个服务为什么冷启动要 40 秒
```

## License

MIT
