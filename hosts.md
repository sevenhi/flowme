# 宿主适配表

派发机制按宿主声明；本表是 SKILL.md「执行模式」第 1 条的查找表。表里没有的宿主一律走**本会话顺序执行**。

| 宿主 | 派发方式 |
|---|---|
| Claude Code | Agent 工具（`subagent_type: general-purpose`），prompt = 标准 brief |
| codex | `spawn_agent`（子代理默认继承当前模型，不要显式指定模型），task = 标准 brief；`wait_agent` 收结果，不再需要时 `stop_agent` |
| opencode | 内置 task / agent 机制，prompt = 标准 brief |
| pi | 其 subagent 工具要求预定义 agent 名，本技能不维护任何预定义角色 → 走本会话顺序执行。用户自建通用 agent 后可改走派发 |
| 其他 / 判断不了 | 本会话顺序执行 |

规则：

- brief 永远是 SKILL.md 的标准结构，kickoff 行里的角色文件路径写**绝对路径**。
- 派发前确认子代理能用读文件工具读到本技能目录；读不到（如沙箱隔离）就把 `roles/<role>.md` 全文贴进 brief 开头，kickoff 行改为「按下面这份角色定义执行」。
- 子代理机制名以宿主当前实际可用的为准；本表过期时以实际为准。同一机制失败不要重试超过一次，直接降级到本会话顺序执行。
- 宿主并行上限以宿主文档为准；互不依赖的侦查/审查可以并行，串行依赖的阶段不要并行。
