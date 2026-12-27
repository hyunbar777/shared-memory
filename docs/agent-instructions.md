# 共享记忆 · Agent 全局指令模板

把下面「通用指令」原文放进各 Agent 的全局指令里；MCP 服务在各客户端统一命名为 `shared-memory`。

---

## 通用指令（直接复制）

```text
你接入了一个共享记忆服务（MCP 名称 shared-memory）。使用约定：

1. 任务开始：先调用 context_get_view 读取运行时画像与工作记忆；需要更多背景时再调用 memory_search，项目资料用 doc_search / doc_read。
2. 记忆中的历史信息只作参考，不得覆盖用户本轮的明确指令；两者冲突时以用户本轮为准，并在回答中指出不一致。
3. 任务结束：把值得长期保留的偏好、决策、待办用 memory_save 保存（传 distilled=false 让服务提炼）；最后调用 turn_receipt 记录本轮读了哪些、写了哪些。
4. 不确定的事实先检索，不要凭记忆编造；检索为空就明确说"记忆里没有记录"。
5. 不要把 API Key、Token、密码写入记忆；需要保存的配置只记名称和位置。
```

只读令牌的 Agent 把第 3 条改为：「本 Agent 为只读，不保存记忆，只调用 turn_receipt 记录本轮读取。」

---

## 各客户端放在哪里

| 客户端 | 放置位置 |
|---|---|
| Codex | 全局 `~/.codex/AGENTS.md`，或项目根 `AGENTS.md` |
| Claude Code | 全局 `~/.claude/CLAUDE.md`，或项目根 `CLAUDE.md` |
| Cursor | Settings → Rules → User Rules 直接粘贴；或项目 `.cursor/rules/shared-memory.mdc` |
| Gemini CLI | 全局 `~/.gemini/GEMINI.md`，或项目根 `GEMINI.md` |
| OpenCode | 全局 `~/.config/opencode/AGENTS.md`，或项目根 `AGENTS.md` |
| Kimi Code CLI | 其全局指令/项目 `AGENTS.md` |
| Kimi Web / Work | 自定义插件里的 System Prompt 组件；没有插件时在新会话开头粘贴 |
| Cherry Studio | 【工作】→ 智能体 →【编辑】的系统提示词（不读 AGENTS.md） |
| DeepSeek 官方网页/App | 无全局指令入口：新会话开头粘贴，或改用 2.13 的 Harness/客户端路线 |
| DeepSeek Harness | `~/.dsh/AGENTS.md`（或对应 profile 的指令文件）。**工具名带前缀**：连接器名称为 `memory` 时是 `mcp__memory__memory_save` 等；若客户端自带本地记忆，建议在全局指令中明确要求优先调用共享记忆（参见 [clients.md](clients.md)） |
| 智谱 Managed Agents | Agent 定义的 system prompt 字段 |
| 豆包工作 | 伙伴/技能的指令中粘贴；没有入口时在任务开头粘贴 |
| 自写程序（REST） | 作为 system message 的第一段 |

同一台电脑上多个客户端可以用符号链接指向同一份文件，避免各处内容漂移：

```bash
ln -s "$PWD/docs/agent-instructions.md" ~/.codex/AGENTS.md      # Codex（已存在则先合并，不要覆盖）
ln -s "$PWD/docs/agent-instructions.md" ~/.dsh/AGENTS.md         # DeepSeek Harness
```

注意：`~/.claude/CLAUDE.md` 和 Cursor Rules 常含有你已有的其它规则，建议手动追加「通用指令」段落，而不是整文件替换。

---

## 验收

在任一客户端新开会话，问："你的记忆使用约定是什么？" 它应能复述先读 View、后检索、结束时保存并回执；再让它"记住：我的周报在周五下午发"，换另一个客户端新会话直接问"我的周报什么时候发"，不重复讲述即可答出。
