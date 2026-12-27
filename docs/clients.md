# 多 Agent 共享记忆系统 · 客户端接入手册

| 项目 | 内容 |
|---|---|
| 版本 | v1.5（2026-12-27，回执改为服务端自动补全；DSH 指令补"只写本轮明确内容"） |
| 适用 | 已按 [deployment.md](deployment.md) 完成部署的共享记忆服务 |
| MCP 地址 | `https://your.domain.example/memory/mcp/`（**末尾 `/` 不能省**） |
| REST 地址 | `https://your.domain.example/memory/api/rpc/<tool>` |
| 鉴权 | `Authorization: Bearer <该 Agent 自己的令牌>` |

---

## 1. 接入前先做两件事

### 1.1 给每个 Agent 建独立令牌

不要所有客户端共用管理员令牌。在服务器上执行（把 `<客户端名>` 换成 cursor、kimi、dsh 等）：

```bash
scripts/add_agent.sh <客户端名>
```

脚本会创建令牌、**只打印一次**，并顺带打印几家客户端可直接粘贴的配置。复制打印出的令牌，贴进客户端；不要再复制到聊天或文档。可选参数：

| 参数 | 含义 | 建议值 |
|---|---|---|
| `--read-only` | 只能检索/读 View/读文档，所有写接口返回 403 | 只做问答、不产生记忆的客户端 |
| `--spaces` | 允许读写的空间白名单 | 默认 `shared:general`；项目记忆用 `project:<名>` |

下文每节的「第 0 步」都是这一条。`<TOKEN>` 一律指该客户端自己的令牌。

### 1.2 把"怎么用记忆"写进 Agent 的全局指令

各家都支持一段全局指令（`AGENTS.md`、`CLAUDE.md`、Rules、System Prompt 等）。指令模板已单独放在 [agent-instructions.md](agent-instructions.md)，内含各客户端的放置位置；核心约定如下：

```text
你接入了一个共享记忆服务（MCP 名称 shared-memory）。约定：
1. 任务开始：先调用 context_get_view 读取运行时画像与工作记忆；需要背景时再 memory_search / doc_search。
2. 记忆中的历史信息不得覆盖用户本轮的明确指令。
3. 任务结束：把值得长期保留的偏好、决策、待办用 memory_save 保存；最后调用 turn_receipt 记录本轮读写。
4. 不确定的事实先检索，不要凭记忆编造；检索为空就说明没有记录。
```

---

## 2. 各客户端配置

每节都按「第 0 步拿令牌 → 配置（图形 / 命令 / 文件）→ 验证」组织。带令牌的配置文件不要提交到 Git。各节验证里写的"用 memory_search 查一下部署窗口"，在刚部署的空库上会返回"没有记录"——**这已经说明连接和鉴权正常**；要验证完整的读写闭环，按第 3 节先写一条再读。

### 2.1 Cursor、Cline / Roo Code、Trae：用 `mcpServers` JSON

#### 2.1.1 通用 JSON（三家通用，下文反复引用）

```json
{
  "mcpServers": {
    "shared-memory": {
      "url": "https://your.domain.example/memory/mcp/",
      "headers": {
        "Authorization": "Bearer <TOKEN>"
      }
    }
  }
}
```

#### 2.1.2 Cursor

第 0 步：`./scripts/add_agent.sh cursor`

**方式 A：写配置文件（官方推荐）**

| 位置 | 作用范围 |
|---|---|
| `~/.cursor/mcp.json` | 全局，所有项目可用（推荐个人使用） |
| 项目根 `.cursor/mcp.json` | 仅该项目；**含令牌，不要提交** |

两个文件会合并，同名以项目级为准。文件不存在时直接写入：

```bash
cat > ~/.cursor/mcp.json <<'EOF'
{
  "mcpServers": {
    "shared-memory": {
      "url": "https://your.domain.example/memory/mcp/",
      "headers": {
        "Authorization": "Bearer <TOKEN>"
      }
    }
  }
}
EOF
```

文件已存在就手动把 `shared-memory` 这一项合并进 `mcpServers`，不要整体覆盖。**保存后重启 Cursor**（配置只在启动时读取）。

**方式 B：图形界面**：Cursor Settings → MCP（部分版本叫 Tools & Integrations）→ Add new MCP server → 名称 `shared-memory`、类型 Streamable HTTP、URL 和 Header 同上 → 保存 → 重启。

**验证**：Cursor Settings → Tools & MCP 列表里 `shared-memory` 显示已连接并展开列出 27 个工具；在 Agent 对话里说"用 memory_search 查一下部署窗口"，首次调用会弹批准。来源：<https://cursor.com/help/customization/mcp>

#### 2.1.3 Cline（VS Code / JetBrains 扩展）与 Cline CLI

第 0 步：`./scripts/add_agent.sh cline`

**扩展：改 JSON（必须走这条路）**。Cline 面板「Remote Servers」标签页没有请求头字段，带 Bearer 的服务要编辑配置文件：

1. 点 Cline 面板顶部的 MCP Servers 图标 → 「Configure」标签 → 「Configure MCP Servers」，打开 `cline_mcp_settings.json`。
2. 把下面这项合并进 `mcpServers`（**`"type": "streamableHttp"` 不能省**，省了会按旧版 SSE 连接）：

```json
{
  "mcpServers": {
    "shared-memory": {
      "type": "streamableHttp",
      "url": "https://your.domain.example/memory/mcp/",
      "headers": {
        "Authorization": "Bearer <TOKEN>"
      },
      "disabled": false,
      "autoApprove": []
    }
  }
}
```

3. 保存，回到 MCP Servers 列表。

**CLI**：

```bash
cline mcp add shared-memory https://your.domain.example/memory/mcp/ \
  --transport http --header "Authorization: Bearer <TOKEN>" --yes
cline mcp          # 进向导，选 List servers 查看
```

**验证**：MCP Servers 列表里 `shared-memory` 亮绿灯，展开可见 27 个工具；工具列表为空多半是 Header 少了 `Bearer ` 前缀。来源：<https://docs.cline.bot/mcp/mcp-overview>

**Roo Code**：面板顶部 MCP 图标 → Edit MCP Config（全局）→ 把 2.1.1 的通用 JSON 合并进 `mcpServers` → 保存，列表出现 `shared-memory` 并列出工具。

#### 2.1.4 Trae

第 0 步：`./scripts/add_agent.sh trae`

1. 右上角「设置」→ 左侧「MCP」，进入 MCP 面板。
2. 右上角「添加」→「手动添加」，弹出「手动配置」窗口。
3. 粘贴 2.1.1 的通用 JSON（Trae 的远程 MCP 就是 `url` + `headers`），点「确认」。
4. 列表出现 `shared-memory`，状态为运行中并显示工具数。

项目级写法：项目根 `.trae/mcp.json` 放同一段 JSON，且要先在 设置 → MCP 打开「启用项目级 MCP」。

**验证**：MCP 面板显示 `shared-memory` 运行中；对话里说"用 memory_search 查一下部署窗口"。来源：<https://docs.trae.cn/ide/add-mcp-servers>

### 2.2 Kimi Code CLI

第 0 步：`./scripts/add_agent.sh kimi`

**方式 A：交互配置**

1. 在 Kimi Code 里输入 `/mcp-config`，选择添加服务器。
2. 连接方式选 HTTP；端点填 `https://your.domain.example/memory/mcp/`。
3. 认证：按提示填请求头 `Authorization: Bearer <TOKEN>`。

**方式 B：写配置文件**。用户级 `~/.kimi-code/mcp.json`（推荐）；项目级 `.kimi-code/mcp.json`（只在受信任的工作区生效，含令牌不要提交）。

```bash
mkdir -p ~/.kimi-code
cat > ~/.kimi-code/mcp.json <<'EOF'
{
  "mcpServers": {
    "shared-memory": {
      "url": "https://your.domain.example/memory/mcp/",
      "headers": { "Authorization": "Bearer <TOKEN>" }
    }
  }
}
EOF
```

不想把令牌写进文件，把 `headers` 换成 `"bearerTokenEnvVar": "SHARED_MEMORY_TOKEN"`，启动前 `export SHARED_MEMORY_TOKEN=<TOKEN>`。旧版 Kimi CLI 路径是 `~/.kimi/mcp.json`，格式相同；以你本机 `kimi` 实际读取的为准。

**验证**：启动 Kimi Code 输入 `/mcp`，`shared-memory` 显示已连接并列出工具。工具调用默认弹确认，YOLO/AFK 模式会自动批准，只在信任时开。来源：<https://www.kimi.com/resources/mcp-use>、<https://www.kimi.ai/resources/kimi-code-introduction>

### 2.3 Claude Code

第 0 步：`./scripts/add_agent.sh claude`

**方式 A：命令行**

```bash
claude mcp add --transport http shared-memory --scope user \
  https://your.domain.example/memory/mcp/ --header "Authorization: Bearer <TOKEN>"
```

`--scope user` 对所有项目生效；`--scope project` 会写进项目根 `.mcp.json`，含令牌不要提交。

**方式 B：写 JSON**

```bash
claude mcp add-json shared-memory --scope user \
  '{"type":"http","url":"https://your.domain.example/memory/mcp/","headers":{"Authorization":"Bearer <TOKEN>"}}'
```

**验证**：

```bash
claude mcp list        # 应显示 shared-memory ... Connected
```

进入会话输入 `/mcp`，`shared-memory` 为 Connected 并列出 27 个工具；让它"用 memory_search 查一下部署窗口"。来源：<https://docs.claude.com/en/docs/claude-code/mcp>

### 2.4 Codex（CLI 与 IDE 扩展共用）

第 0 步：`./scripts/add_agent.sh codex`

Codex 的令牌通过环境变量传入，不写进配置文件。先在**启动 Codex 的那个终端**里设置：

```bash
export SHARED_MEMORY_TOKEN=<TOKEN>
echo 'export SHARED_MEMORY_TOKEN=<TOKEN>' >> ~/.zshrc   # 可选：以后新开终端自动生效
```

**方式 A：命令行**

```bash
codex mcp add shared-memory --url https://your.domain.example/memory/mcp/ \
  --bearer-token-env-var SHARED_MEMORY_TOKEN
```

**方式 B：写 `~/.codex/config.toml`**（文件已存在就把这一段追加到末尾）：

```toml
[mcp_servers.shared-memory]
url = "https://your.domain.example/memory/mcp/"
bearer_token_env_var = "SHARED_MEMORY_TOKEN"
# 可选：只放开检索类工具
# enabled_tools = ["memory_search", "context_get_view", "doc_search", "doc_read", "memory_get_profile"]
```

配置只在启动时读取，改完**重启 Codex**。

**验证**：

```bash
codex mcp list        # 列表里有 shared-memory
```

新开 Codex 会话输入 `/mcp`，确认 `shared-memory` 下有工具；问"用 memory_search 查一下部署窗口"。来源：<https://developers.openai.com/codex/mcp>

### 2.5 Gemini CLI

第 0 步：`./scripts/add_agent.sh gemini`

**方式 A：命令行**

```bash
gemini mcp add -t http -s user -H "Authorization: Bearer <TOKEN>" \
  shared-memory https://your.domain.example/memory/mcp/
```

`-s user` 写到用户级；不写默认是项目级。

**方式 B：写 `~/.gemini/settings.json`**（注意字段是 `httpUrl`，不是 `url`）：

```json
{
  "mcpServers": {
    "shared-memory": {
      "httpUrl": "https://your.domain.example/memory/mcp/",
      "headers": { "Authorization": "Bearer <TOKEN>" }
    }
  }
}
```

**验证**：

```bash
gemini mcp list       # 应显示 ✓ shared-memory ... Connected
```

进入 Gemini CLI 输入 `/mcp`，状态为 CONNECTED 并列出工具。来源：<https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md>

### 2.6 OpenCode

第 0 步：`./scripts/add_agent.sh opencode`

**方式 A：命令行（写入全局配置）**

```bash
opencode mcp add shared-memory --global --url https://your.domain.example/memory/mcp/ \
  --header 'Authorization=Bearer <TOKEN>'
```

**方式 B：写 `~/.config/opencode/opencode.json`**（全局；项目级是项目根 `opencode.json`）。OpenCode 远程服务器默认走 OAuth，用静态令牌必须 `"oauth": false`：

```jsonc
{
  "mcp": {
    "servers": {
      "shared-memory": {
        "type": "remote",
        "url": "https://your.domain.example/memory/mcp/",
        "oauth": false,
        "headers": { "Authorization": "Bearer <TOKEN>" }
      }
    }
  }
}
```

改完文件重启 OpenCode。

**验证**：

```bash
opencode mcp list     # 应显示 ✓ shared-memory  connected
```

在 OpenCode 里输入 `/mcps` 可查看、连接或断开服务器；连接正常后问"用 memory_search 查一下部署窗口"。来源：<https://opencode.ai/docs/mcp-servers/>

### 2.7 DeepSeek Harness（DSH）

DSH 内置 `@deepseek-ai/dsh-mcp-client`，每个 MCP 服务器配一条插件条目，工具名注册为 `mcp__<serverName>__<tool>`（本系统 serverName 用 `memory`，即 `mcp__memory__memory_search`）。

**第 0 步：拿令牌和现成配置**（服务器上执行，输出里 DSH 段落可直接复制）：

```bash
scripts/add_agent.sh dsh
```

**方式 A：图形界面（推荐，需要较新版本）**

1. 升级 DSH（0.3.0-rc.4 起有「连接器」面板）：桌面端检查更新，或 `npm i -g @deepseek-ai/dsh@latest`。
2. 打开 DSH → 左下角【插件】→「实验性插件」分组 → 开启【连接器】开关。
3. 左侧「已安装」里出现「连接器」分组，点分组标题栏的「+」→「添加 MCP 服务器」。
4. 名称填 `memory`（**这个名称就是工具名前缀**，填别的名字工具就叫 `mcp__<名字>__…`）；传输方式选 `streamable-http`；URL 填 `https://your.domain.example/memory/mcp/`；认证选「Bearer 令牌」填 `<TOKEN>`；保存。
5. 点条目右侧「测试连接」，出现“连接成功，共 27 个工具”即完成。

**方式 B：写配置文件（任何版本都行，最稳）**

文件路径：`~/.dsh/profiles/web/cordis.patch.yml`（只对 Web 端生效）；写 `~/.dsh/cordis.patch.yml` 则对所有 profile 生效。这是**补丁文件**：新条目必须放在 `- insert:` 块里，直接写 `- id:` 会被当成“修改已有条目”，启动时报 `patch: entry … not found`。文件已存在时把下面的块**合并进去，别整体覆盖**。

```yaml
- insert:
  - id: mcp-shared-memory
    name: '@deepseek-ai/dsh-mcp-client'
    config:
      serverName: memory
      transport: streamable-http
      url: https://your.domain.example/memory/mcp/
      headers:
        Authorization: "Bearer <TOKEN>"
```

终端逐行执行（文件不存在时）：

```bash
mkdir -p ~/.dsh/profiles/web
cat > ~/.dsh/profiles/web/cordis.patch.yml <<'EOF'
- insert:
  - id: mcp-shared-memory
    name: '@deepseek-ai/dsh-mcp-client'
    config:
      serverName: memory
      transport: streamable-http
      url: https://your.domain.example/memory/mcp/
      headers:
        Authorization: "Bearer <TOKEN>"
EOF
```

然后：

```bash
dsh web              # 启动（首次会打开浏览器）
dsh --dump-config    # 另开终端验证：输出里能搜到 mcp-shared-memory
```

不想把令牌写死在文件里，可改成环境变量注入（`headers` 里换这两行，启动前 `export SHARED_MEMORY_TOKEN=<TOKEN>`）：

```yaml
        Authorization: !!js '`Bearer ${process.env.SHARED_MEMORY_TOKEN}`'
```

`!!js` 让值按 JS 求值；环境变量没设时这行解析不出字符串，会配置校验失败——用这种写法必须先 export。

**验证（两种方式通用）**：工具名前缀 = 名称（方式 A）/ `serverName`（方式 B），名称是 `memory` 时工具为 `mcp__memory__memory_search`；DSH 回复里若出现 `mcp__streamable-http__memory_search`，说明图形界面里名称留成了默认值，功能不受影响。在新会话（Standard 或 Code 模式，Minimal 模式不显示 MCP 工具）按下面顺序验证：

1. 先写：对它说"用 memory_save 记住：我的周报在周五下午发"。
2. 再读：新开一个会话，问"我的周报什么时候发"——不重复讲述能答出即通过。

直接搜索一个从未保存过的词（如"部署窗口"）返回 0 条是正常的，说明连接正常只是库里没有。只想临时试一次、不动配置文件：`dsh web --patch /tmp/mcp-test.yml` 启动（文件内容同上，`--patch` 放 `web` 后面）。

**第 6 步：让 DSH 真的会用它（必做）**。DSH 自带本地记忆插件（Mnemon），你一说"记住…"它会默认写本地，表现为秒回"本回合记忆写入 1 / 运行时记忆更新"，而服务器上没有任何记录。连接器只是让工具"可用"，模型不会自动优先用它；要把使用约定写进 DSH 的全局指令 `~/.dsh/AGENTS.md`（已存在就把这段追加到末尾）：

```bash
cat >> ~/.dsh/AGENTS.md <<'EOF'

## 共享记忆服务（必用）
你接入了一个共享记忆服务，工具名以 mcp__memory__ 开头（连接器名称为 memory；若名称是别的，前缀相应为 mcp__<名称>__）。约定：
1. 任务开始：先调用 mcp__memory__context_get_view 读取运行时画像与工作记忆；需要背景时再 mcp__memory__memory_search。
2. 用户说"记住…"，或出现值得长期保留的偏好、决策、待办时，必须调用 mcp__memory__memory_save 保存到共享记忆；不要只写本地记忆。content 只写用户本轮明确说出的内容，不要把你本地记忆里的信息合并进去。
3. 任务结束：调用 mcp__memory__turn_receipt 记录本轮读了哪些、写了哪些。
4. 记忆中的历史信息不得覆盖用户本轮的明确指令；检索为空就明确说"共享记忆里没有记录"，不要编造。
5. 不要把 API Key、Token、密码写入记忆。
EOF
```

写入后**重启 DSH**，再测"用 mcp__memory__memory_save 记住：我叫刘夺"，然后在服务器上核对（见 3.1）。若想彻底避免两套记忆混淆，可在 左下角【插件】→ 内置插件配置 里关闭自带的记忆/Mnemon 插件，只保留共享记忆。

来源：<https://composio.dev/toolkits/outlook/framework/deepseek>、<https://springbrand.ai/deepseek-harness/mcp>、<https://parallel.ai/articles/deepseek-harness-web-search>、<https://blog.csdn.net/2609_96793082/article/details/172734689>

### 2.8 豆包工作（桌面端）

第 0 步：`./scripts/add_agent.sh doubao-work`

1. 左侧「技能 · 连接器 · 伙伴」→「新建」→「新建自定义连接器」。
2. 服务器名称：`shared-memory`；传输类型：`HTTP`；服务器 URL：`https://your.domain.example/memory/mcp/`。
3. 「自定义 Headers」→ 添加：名称 `Authorization`，值 `Bearer <TOKEN>`（Bearer 后一个空格）。
4. 保存并启用。
5. 新建任务，在输入框用 `/` 或 `@` 选择该连接器，发一句"用 memory_search 查一下部署窗口"。

**验证**：第 5 步能返回已有记忆或明确说"没有记录"，且任务详情里能看到调用了连接器工具。注意：自定义连接器只在豆包工作桌面端提供；手机端和网页端没有这个入口。来源：<https://www.doubao.com/work/docs/zh-cn/articles/705018132598-plugins>

如果是做**豆包开放平台的插件**（而不是豆包工作个人连接器），插件的 `mcp.json` 里 `headers` 只允许放非敏感固定头，不能放真实 Token；静态 Bearer 需要走企业自建插件的鉴权扩展。个人使用直接用上面的自定义连接器即可。来源：<https://open.doubao.com/document/plugin-docs-center/02-mcp/01-mcp-server/configuration-and-examples>

### 2.9 智谱 GLM（Managed Agents）

第 0 步：`./scripts/add_agent.sh glm`

GLM 把"连哪个服务器"和"用什么令牌"分开存：Agent 定义里只写 URL，令牌放进**凭据库（Vault）**，创建会话时引用。下面两条路线任选。

**方式 A：控制台**

1. 打开智谱开放平台的 Managed Agents，新建或编辑 Agent。
2. 在 Agent 定义的**工具区域**添加 MCP 服务器：名称 `shared-memory`，URL `https://your.domain.example/memory/mcp/`，权限保持默认（或改为每次确认），保存 Agent。
3. 在「凭据管理」新建一个凭据库，添加一条凭据：类型 `static_bearer`，`mcp_server_url` 填同一个 URL，token 填 `<TOKEN>`。
4. 创建会话时，在"鉴权凭据"里选择这个凭据库，启动会话。

**方式 B：API**（`$BASE_URL`、版本头按智谱文档与你账号区域填写）

```bash
# 1. 创建 Agent（只声明 URL，不含令牌）
curl -sS "$BASE_URL/v1/agents" \
  -H "Authorization: Bearer $ZHIPUAI_API_KEY" \
  -H "zai-version: 2026-05-26" \
  -H "zai-beta: managed-agents-2026-09-22" \
  -H "content-type: application/json" \
  -d '{
    "name": "Memory Agent",
    "model": "glm-5.3",
    "mcp_servers": [
      {"type": "url", "name": "shared-memory", "url": "https://your.domain.example/memory/mcp/"}
    ],
    "tools": [
      {"type": "agent_toolset_20260601"},
      {"type": "mcp_toolset", "mcp_server_name": "shared-memory"}
    ]
  }'
# 记下返回的 id → AGENT_ID

# 2. 创建凭据库，并添加 static_bearer 凭据（接口见智谱文档「凭据管理」）
#    mcp_server_url = https://your.domain.example/memory/mcp/   token = <TOKEN>
# 记下凭据库 id → VAULT_ID

# 3. 创建会话时引用凭据库
curl -sS "$BASE_URL/v1/sessions" \
  -H "Authorization: Bearer $ZHIPUAI_API_KEY" \
  -H "zai-version: 2026-05-26" \
  -H "zai-beta: managed-agents-2026-09-22" \
  -H "content-type: application/json" \
  -d "{\"agent\":\"$AGENT_ID\",\"environment_id\":\"$ENVIRONMENT_ID\",\"vault_ids\":[\"$VAULT_ID\"]}"
```

**验证与易错点**：

- 会话里问"用 memory_search 查一下部署窗口"，应能返回结果。
- 创建会话**不会预检连通性**：地址或令牌错了会话照样启动，但会收到带 `mcp_server_name` 的 `session.error` 事件，工具不可用。
- `mcp_toolset` 里的 `mcp_server_name` 必须和 `mcp_servers` 里的 `name` 完全一致；更新 Agent 时 `tools` 和 `mcp_servers` 要在同一次请求里一起改。
- 凭据按 URL 匹配，Vault 里的 `mcp_server_url` 必须与 Agent 里声明的 URL 相同（含末尾 `/`）。
- MCP 工具默认 `always_allow` 直接执行；要逐次确认，把 `mcp_toolset` 权限改为 `always_ask`。

来源：<https://docs.bigmodel.cn/cn/managed-agents/mcp>、<https://docs.bigmodel.cn/cn/managed-agents/vaults>

### 2.10 不支持 MCP 的客户端：走 REST

第 0 步：`./scripts/add_agent.sh rest-client`

任何能发 HTTP 的程序（脚本、自动化工具、DeepSeek API 自写代码）直接调 RPC，与 MCP 共用同一套业务逻辑和权限。先看有哪些工具：

```bash
curl -sS https://your.domain.example/memory/api/tools \
  -H "Authorization: Bearer <TOKEN>"
```

检索、保存各一条：

```bash
curl -sS https://your.domain.example/memory/api/rpc/memory_search \
  -H "Authorization: Bearer <TOKEN>" -H 'Content-Type: application/json' \
  -d '{"query":"部署窗口","limit":5}'

curl -sS https://your.domain.example/memory/api/rpc/memory_save \
  -H "Authorization: Bearer <TOKEN>" -H 'Content-Type: application/json' \
  -d '{"content":"用户偏好：回答先给结论再给依据","distilled":true,"type":"profile","tier":"runtime"}'
```

**验证**：先 `memory_search`（可能为空）→ `memory_save` 一条 → 再 `memory_search` 同一主题，能搜到刚保存的内容即闭环成功。排错时去掉 `-sS` 后面的 `-f`（如果加了），直接看返回的 JSON 错误码。工具名与参数见部署包 `app/main.py` 的 `dispatch` 表。

### 2.11 Cherry Studio（桌面客户端）

第 0 步：`./scripts/add_agent.sh cherry`

官方支持远程 Streamable HTTP 与自定义请求头，界面路径：【设置】→【MCP】→【MCP 服务器】→【添加】。两种填法：

1. **从 JSON 导入**（推荐，一次到位）：添加菜单里选【从 JSON 导入】，粘贴下面内容后确认：

```json
{
  "mcpServers": {
    "shared-memory": {
      "type": "streamableHttp",
      "url": "https://your.domain.example/memory/mcp/",
      "headers": {
        "Authorization": "Bearer <TOKEN>"
      }
    }
  }
}
```

**`"type": "streamableHttp"` 字段不能省**：缺了它，JSON 导入会把条目存成本地 stdio 服务器而不是远程服务器，连接必失败。

2. **手动新建**：类型选 Streamable HTTP（部分版本显示为 HTTP / 可流式传输的 HTTP），URL 填 `https://your.domain.example/memory/mcp/`，请求头加 `Authorization` = `Bearer <TOKEN>`。

保存后打开服务器开关，**还要绑定到智能体**：【工作】→ 智能体 →【编辑】→【MCP】里启用 shared-memory，否则聊天中不会调用工具。**这个绑定是按智能体走的**：新建一个智能体、或换到没绑过的智能体聊天，MCP 默认就是关的，服务器那边一条请求都收不到。全局指令放进该智能体的系统提示词（Cherry Studio 不读 AGENTS.md）。

**模型也要单独勾「工具」**：设置 → 模型服务 → 对应服务商 → 点模型「编辑」→ 模型类型勾上「工具」。每新加一个模型（换服务商也一样）都要重新勾，Cherry Studio 不会继承。

**别用会改写工具调用的中转服务商**：实测某中转（模型 ID 形如 `ofox/deepseek-v4.1-flash`）会把模型返回的工具调用以 `<tool_call>{"name": "context_get_view", "arguments": {}}</tool_call>` 这种**正文文字**吐出来，Cherry Studio 看到的只是普通文本，不会执行，服务器也收不到 tools/call；模型随后还会编一句"记忆里没有记录"。遇到回复里出现 `<tool_call>` 字样，直接换 DeepSeek 官方 API 或硅基流动（`deepseek-ai/DeepSeek-V4-Flash` 已验证可用），不要在原服务商上继续调。

**验证**：服务器状态变为正常，详情页能看到 27 个工具；在和该智能体的聊天里发"用 memory_search 查一下部署窗口"。要确认链路真的通了，发消息前先开着日志：

```bash
docker compose logs -t -f memory-api 2>&1 | grep -E "Processing request|POST /mcp"
```

正常顺序：`InitializeRequest` → `ListToolsRequest` → 发消息后出现 `CallToolRequest`。前两步都没有 = 这个智能体没开 MCP；有前两步没第三步 = 模型没有真正调用（看回复里是否出现 `<tool_call>` 文字）。导出的服务器 JSON 会原样包含令牌，不要分享。来源：<https://cherryai.com.cn/docs/zh-cn/advanced-basic/extensions/mcp/>

### 2.12 Kimi Web / Kimi Work / Kimi Hosted Agents

Kimi 官方把 MCP 接入分成四条路：Kimi Code（2.2）、Kimi Web / Work 插件、Hosted Agents、API + MCP SDK。后三条如下。

#### 2.12.1 Kimi Web / Kimi Work：用插件构建器做个人插件

第 0 步：`./scripts/add_agent.sh kimi-web`

1. 左侧边栏【插件】→ 插件市场 → 「自定义插件」（Kimi Work 右上角是「+ Custom Plugin」），打开插件构建器。
2. 用自然语言说明需求，**只给 URL、不要在对话里写令牌**，让构建器走它指定的认证流程。可直接粘贴：

```text
创建一个个人 MCP 插件，名称 shared-memory。它连接的 MCP 服务器地址是
https://your.domain.example/memory/mcp/（Streamable HTTP），
鉴权方式是请求头 Authorization: Bearer <令牌>，令牌请通过认证流程向我要。
插件只做两件事：检索记忆（memory_search、context_get_view）和保存记忆（memory_save）。
生成并验证插件文件，然后注册到我的个人市场。
```

3. 构建完成后，【插件】→【个人】找到新插件，点「安装」或「+」。
4. 在输入框用 `/` 选择该插件，先发只读请求："用 memory_search 查一下部署窗口，不要保存任何内容"。

**验证**：第 4 步返回已有记忆或"没有记录"，且没有报连接错误。注意：Kimi Web 目前只支持插件里的 MCP 和 Skills 组件，Kimi Work 支持更完整的插件定义。来源：<https://www.kimi.com/resources/mcp-use>、<https://www.kimi.com/en/help/plugins-and-skills/overview>

#### 2.12.2 Kimi Hosted Agents：Agent 声明 URL，令牌进凭据库

第 0 步：`./scripts/add_agent.sh kimi-hosted`

API 域名按账号所在平台：国际站 `https://api.moonshot.ai`，国内站 `https://api.moonshot.cn`；请求头 `kimi-api-version: 2026-09-01-beta`。

```bash
# 1. 创建 Agent，只声明 MCP 服务器的 URL
curl -X POST https://api.moonshot.cn/v1/agents \
  -H "Authorization: Bearer $KIMI_API_KEY" \
  -H "kimi-api-version: 2026-09-01-beta" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Memory Agent",
    "model": {"id": "kimi-k3.1-pro"},
    "system": "你接入了一个共享记忆服务。任务开始先调用 context_get_view，需要背景时 memory_search，任务结束用 memory_save 保存值得长期保留的内容并调用 turn_receipt。",
    "mcp_servers": [
      {"type": "url", "name": "shared-memory", "url": "https://your.domain.example/memory/mcp/"}
    ]
  }'
# 记下返回的 id → AGENT_ID

# 2. 创建凭据库
curl -X POST https://api.moonshot.cn/v1/vaults \
  -H "Authorization: Bearer $KIMI_API_KEY" \
  -H "kimi-api-version: 2026-09-01-beta" \
  -H "Content-Type: application/json" \
  -d '{"display_name": "Shared Memory Credentials"}'
# 记下返回的 id → VAULT_ID

# 3. 往凭据库里写 static_bearer 凭据（mcp_server_url 必须与 Agent 里的 URL 一致）
curl -X POST "https://api.moonshot.cn/v1/vaults/$VAULT_ID/credentials" \
  -H "Authorization: Bearer $KIMI_API_KEY" \
  -H "kimi-api-version: 2026-09-01-beta" \
  -H "Content-Type: application/json" \
  -d '{
    "display_name": "shared-memory bearer",
    "auth": {
      "type": "static_bearer",
      "mcp_server_url": "https://your.domain.example/memory/mcp/",
      "token": "<TOKEN>"
    }
  }'

# 4. 创建云端执行环境（已有可复用）
curl -X POST https://api.moonshot.cn/v1/environments \
  -H "Authorization: Bearer $KIMI_API_KEY" \
  -H "kimi-api-version: 2026-09-01-beta" \
  -H "Content-Type: application/json" \
  -d '{"name":"Memory Agent Env","config":{"type":"cloud"}}'
# 记下返回的 id → ENVIRONMENT_ID

# 5. 创建会话，绑定凭据库
curl -X POST https://api.moonshot.cn/v1/sessions \
  -H "Authorization: Bearer $KIMI_API_KEY" \
  -H "kimi-api-version: 2026-09-01-beta" \
  -H "Content-Type: application/json" \
  -d "{\"agent\":\"$AGENT_ID\",\"environment_id\":\"$ENVIRONMENT_ID\",\"vault_ids\":[\"$VAULT_ID\"]}"
```

装了官方 CLI（`kha`）的话，第 1 步可换成 `kha agents create --file -`，其余同理。声明了 `mcp_servers` 后服务器上的工具**自动全部可用**，不需要再写 `mcp_toolset`；只有要限制个别工具时才加。

**验证与易错点**：会话里问"用 memory_search 查一下部署窗口"。Agent 里不能放令牌（`headers` 只接受非敏感头）；更新 Agent 时 `mcp_servers` 整个数组会被替换，别漏掉已有的服务器。来源：<https://platform.kimi.ai/docs/hosted-agents/mcp>、<https://platform.kimi.ai/docs/hosted-agents/vaults>

#### 2.12.3 Kimi API + MCP SDK 自研

自己写 MCP 客户端编排工具调用，适合把记忆服务嵌进自有应用；服务器地址与鉴权同上。

### 2.13 DeepSeek 官方网页 / App

结论先说：**DeepSeek 官方网页版和 App 本身不是 MCP 客户端**，MCP 桥只存在于 DeepSeek Harness（2.7）里，网页聊天不会因此获得外部工具能力。要用 DeepSeek 模型 + 共享记忆，走以下三条路之一：

1. **DeepSeek Harness（首选，官方路径）**：见 2.7，模型与记忆工具都在官方 Harness 内。
2. **把 DeepSeek 当后端模型，装进支持 MCP 的客户端**（个人最省事：Cherry Studio + DeepSeek）：
   - 在 DeepSeek 开放平台申请 API Key（`base_url` 为 `https://api.deepseek.com`，模型名如 `deepseek-flash`）。
   - Cherry Studio →【设置】→【模型服务】→ 找到 DeepSeek，填入 API Key 并启用，把默认模型设为 DeepSeek。
   - 按 2.11 加入 shared-memory MCP 并绑定到智能体。
   - 新建对话选 DeepSeek 模型，发"用 memory_search 查一下部署窗口"。同一做法也适用于 Codex（2.4）、Claude Code（2.3）、OpenCode（2.6）。
3. **REST 自写**：见 2.10，任何能发 HTTP 的代码或自动化直接调 RPC。

来源：<https://api-docs.deepseek.com/zh-cn/index.html>

---

## 3. 接入验收（每个客户端都做）

系统刚部署时记忆库是空的，所以验收顺序是**先写、再读**：

1. 客户端的 MCP 面板/`/mcp` 命令里能看到 27 个工具（名称含 `memory_search`、`memory_save`、`skill_backtest`）。
2. 在客户端 A（可写令牌）执行："用 memory_save 记住：我的周报在周五下午发"。保存走受监督流程（LLM 提炼 + 去重），返回成功回执即可。
3. 客户端 B 新开会话问"我的周报什么时候发"，**不重复讲述**即可答出；A、B 可以是同一个客户端的两个新会话。
4. 此刻再搜一个从未保存过的词（如"部署窗口"），应明确回答"记忆里没有记录"而不是编造——这是空结果的正确表现。
5. 只读令牌的客户端尝试 `memory_save`，应返回 403 `read_only_agent`。

### 3.1 怎么分清"客户端自带记忆"和"共享记忆"

DSH 等客户端有自己的本地记忆插件（如 Mnemon），它会自动记录对话，和本服务是两套独立的东西，可能同时在跑。Agent 答对了，不等于写进了共享库。三种判断方法，由快到准：

1. **看工具名**：对话里的工具调用以 `mcp__` 开头（如 `mcp__streamable-http__memory_save`）才是本服务；客户端自带工具没有这个前缀。也可以直接问它"刚才调用的工具全名是什么"。
2. **看服务器记录**（只有经过本服务才会留下痕迹）：

   ```bash
   docker compose exec postgres psql -U shared_memory -d shared_memory -c "SELECT id, source_agent, type, left(summary,40) AS summary, created_at FROM memories ORDER BY id DESC LIMIT 5;"
   # 在你的反向代理容器/宿主机上查看最近访问：
   # docker logs --since 10m <your-nginx-container> 2>&1 | grep -c "memory/mcp"
   ```

   第一条查最近写入的记忆及来源 Agent；第二条数最近 10 分钟打到记忆服务的请求数。Agent 说"记住了"但表里没有它的新行，就是存进了客户端本地。
3. **跨客户端对读**（最终验收）：在 DSH 里保存一条，换到 Cherry Studio 或直接用 REST 查：

   ```bash
   curl -sS https://your.domain.example/memory/api/rpc/memory_search \
     -H "Authorization: Bearer <TOKEN>" -H 'Content-Type: application/json' \
     -d '{"query":"周报","limit":5}'
   ```

   客户端本地记忆别的程序绝对看不到；另一边能查到，就只能是共享记忆在起作用。反过来，在 Cherry Studio 里存一条、DSH 新会话能答出，也证明 DSH 读的是共享库。

补充：服务端会自己记录每次检索/读 View（`read_log`），`turn_receipt` 调用时即使客户端传空参数，也会自动补全本轮的读取与写入；所以查看回执也能判断某一轮到底有没有经过共享服务：

```bash
docker compose exec postgres psql -U shared_memory -d shared_memory -c "SELECT id, agent, reads, writes FROM turn_receipts ORDER BY id DESC LIMIT 3;"
```

---

## 4. 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| 连接失败，提示重定向到 `https://your.domain.example/mcp/` | 地址漏了末尾 `/`，被 307 重定向且丢失 `/memory` 前缀 | URL 必须是 `.../memory/mcp/` |
| 401 unauthorized | 令牌错误/为空，或 Header 不是 `Authorization: Bearer <token>`（Bearer 后一个空格） | 重新运行 `add_agent.sh` 生成，注意大小写 |
| 403 `read_only_agent` | 用了 `--read-only` 令牌调用写接口 | 换可写令牌，或去掉 `--read-only` 重建 |
| 403 `space_not_allowed:<空间>` | 令牌白名单不含该空间 | 建令牌时用 `--spaces` 加入，或由管理员操作 |
| 400 `agent_already_has_token` | 同名 Agent 已有令牌 | 换名字，或让管理员删除旧令牌行后重建 |
| 503 `upstream_error:429` | 模型服务商限流 | 服务已自动重试一次；稍后再试，或在 `.env` 换更高额度的 Key |
| 503 `llm_not_configured` / 检索返回 `embedding_not_configured` | `.env` 模型配置为空或 BASE_URL 填错 | 按《部署教程》3 节检查，BASE_URL 只填到 `/v1` |
| Cursor 改了 `mcp.json` 没反应 | 配置只在启动时读取 | 重启 Cursor |
| Cline 服务器在列表里但工具为空 | JSON 缺 `"type": "streamableHttp"`，按旧版 SSE 连接 | 补上 type 字段 |
| Codex 看不到服务器 / 401 | 改完配置没重启，或启动 Codex 的终端没 `export SHARED_MEMORY_TOKEN` | 重启 Codex；在同一个终端先 export |
| Gemini 显示 Disconnected | 配置用了 `url`（走 SSE）而不是 `httpUrl` | 改为 `httpUrl` |
| OpenCode 显示 needs authentication | 远程服务器默认走 OAuth | 配置里加 `"oauth": false` |
| 豆包手机端找不到自定义连接器 | 该功能仅在桌面端 | 在电脑端配置 |
| Cherry Studio 导入后显示为本地命令/连接失败 | JSON 导入缺 `"type": "streamableHttp"`，被存成 stdio | 补上 type 字段重新导入 |
| Cherry Studio 连上了但聊天不调用工具 | 服务器未绑定到当前智能体 | 【工作】→ 智能体 →【编辑】→【MCP】中启用 |
| Cherry Studio 换模型/新开智能体后 MCP 又不工作，服务器无任何请求 | 智能体绑定和模型「工具」能力都是按对象单独设的 | 该智能体重新启用 MCP；该模型重新勾「工具」 |
| 回复里出现 `<tool_call>{...}</tool_call>` 文字，服务器没有 tools/call | 中转服务商把工具调用当正文返回 | 换 DeepSeek 官方 API 或硅基流动 |
| DeepSeek 网页版里找不到 MCP 设置 | 官方网页/App 不是 MCP 客户端，桥在 Harness 内 | 按 2.13 选 Harness / 第三方客户端 / REST |
| DSH 启动报 `patch: entry … not found` | 新条目没放进 `insert:` 块，被当成修改已有条目 | 按 2.7 的 YAML 改成 `- insert:` 开头 |
| DSH 里看不到 MCP 工具 | Minimal 模式只暴露 bash 等内置工具，会隐藏 MCP | 开 Standard 或 Code 模式；或 `dsh --dump-config` 确认条目已合入 |
| GLM / Kimi 托管会话启动了但工具不可用 | 创建会话不预检连通性，凭据或 URL 不匹配 | 看 `session.error` 里的 `mcp_server_name`；核对 Vault 里 `mcp_server_url` 与 Agent 的 URL 完全一致 |
| 客户端提示 Host 校验失败 | 服务端根据 `.env` 中的 `PUBLIC_BASE_URL` 放行 Host | 不要用 IP 或其它域名访问；请确保 `.env` 的 `PUBLIC_BASE_URL` 与实际访问域名一致，或按需扩展 `PUBLIC_BASE_URL` 配置 |

---

## 5. 令牌与权限管理

- 令牌只存哈希，服务端无法反查明文；丢了请使用 `token_rotate` 轮换。
- 推荐使用管理员 REST RPC 管理（无需直连数据库）：
  - 查看令牌：`POST /api/rpc/token_list`
  - 吊销令牌：`POST /api/rpc/token_revoke`，Body `{"agent":"<name>"}`（立即生效）
  - 轮换令牌：`POST /api/rpc/token_rotate`，Body `{"agent":"<name>"}`（旧令牌立即失效，返回新令牌）
  - 空间管理：`POST /api/rpc/space_list` / `POST /api/rpc/space_create`
- 若需通过数据库查看：`docker compose exec postgres psql -U shared_memory -d shared_memory -c "SELECT agent,read_only,allowed_spaces,created_at,expires_at,revoked_at FROM api_tokens;"`
- 管理员令牌（`.env` 的 `MCP_AUTH_TOKEN`）只用于建令牌、处理审核，不要分发给客户端。
