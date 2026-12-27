#!/usr/bin/env bash
# Create an independent token for one agent and print ready-to-paste client configs.
# usage: ./scripts/add_agent.sh <agent-name> [--read-only] [--spaces shared:general,project:x]
set -euo pipefail
REPO_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$REPO_DIR"
AGENT=${1:?usage: add_agent.sh <agent-name> [--read-only] [--spaces a,b]}
shift
READ_ONLY=false
SPACES=''
while [ $# -gt 0 ]; do
  case "$1" in
    --read-only) READ_ONLY=true; shift ;;
    --spaces) SPACES=$(python3 -c 'import json,sys; print(json.dumps([x.strip() for x in sys.argv[1].split(",") if x.strip()]))' "$2"); shift 2 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done
python3 - "$AGENT" "$READ_ONLY" "$SPACES" <<'PY'
import json, os, sys, urllib.request, urllib.error
from pathlib import Path

values = {}
env_path = Path('.env')
if env_path.exists():
    for line in env_path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            values[k.strip()] = v.strip()

def cfg(key, default=''):
    return os.environ.get(key, values.get(key, default))

agent = sys.argv[1]
read_only = sys.argv[2] == 'true'
raw_spaces = sys.argv[3]
if raw_spaces:
    spaces = json.loads(raw_spaces)
else:
    spaces = [s.strip() for s in cfg('DEFAULT_ALLOWED_SPACES', 'shared:general').split(',') if s.strip()]

admin = cfg('MCP_AUTH_TOKEN')
if not admin:
    sys.exit('MCP_AUTH_TOKEN is missing in .env or environment')

api_port = cfg('API_PORT', '18080')
local_base = cfg('LOCAL_API_URL', f'http://127.0.0.1:{api_port}').rstrip('/')
req = urllib.request.Request(
    f'{local_base}/api/rpc/token_create',
    data=json.dumps({'agent': agent, 'read_only': read_only, 'allowed_spaces': spaces}).encode(),
    method='POST', headers={'Authorization': 'Bearer ' + admin, 'Content-Type': 'application/json'})
try:
    with urllib.request.urlopen(req, timeout=30) as response:
        body = json.load(response)
except urllib.error.HTTPError as exc:
    sys.exit(f'token_create failed: {exc.code} {exc.read().decode()}')

token = body['token']
url = (cfg('PUBLIC_BASE_URL', f'http://127.0.0.1:{api_port}').rstrip('/')
       + cfg('PUBLIC_PATH_PREFIX', '').rstrip('/') + '/mcp/')
bearer = 'Bearer ' + token
print(f'agent={agent} read_only={read_only} spaces={spaces}')
print(f'AGENT_TOKEN={token}')
print('# 令牌只显示这一次；贴进客户端配置后不要再复制到聊天或文档。\n')

print('== 通用 mcpServers JSON：Cursor / Cline / Roo Code / Trae / Kimi(~/.kimi/mcp.json) ==')
print(json.dumps({'mcpServers': {'shared-memory': {'url': url, 'headers': {'Authorization': bearer}}}},
                 indent=2, ensure_ascii=False))
print('\n== Claude Code ==')
print(f'claude mcp add --transport http shared-memory --scope user {url} --header "Authorization: {bearer}"')
print('\n== Kimi Code CLI ==')
print(f'kimi mcp add --transport http shared-memory {url} --header "Authorization: {bearer}"')
print('\n== Gemini CLI ==')
print(f'gemini mcp add -t http -s user -H "Authorization: {bearer}" shared-memory {url}')
print('\n== OpenCode（写入 opencode.jsonc；关闭 OAuth，走请求头鉴权）==')
print(json.dumps({'mcp': {'servers': {'shared-memory': {'type': 'remote', 'url': url, 'oauth': False,
                                                      'headers': {'Authorization': bearer}}}}},
                 indent=2, ensure_ascii=False))
print('\n== Codex（~/.codex/config.toml，令牌放环境变量）==')
print('[mcp_servers.shared-memory]')
print(f'url = "{url}"')
print('bearer_token_env_var = "SHARED_MEMORY_TOKEN"')
print(f'# 启动前：export SHARED_MEMORY_TOKEN={token}')
print('\n== DeepSeek Harness（写入 ~/.dsh/cordis.patch.yml 的 insert 块，或导出环境变量后引用）==')
print('- insert:')
print('  - id: mcp-shared-memory')
print("    name: '@deepseek-ai/dsh-mcp-client'")
print('    config:')
print('      serverName: memory')
print('      transport: streamable-http')
print(f'      url: {url}')
print('      headers:')
print(f'        Authorization: "{bearer}"')
print('\n== 豆包工作：技能 · 连接器 · 伙伴 → 新建 → 新建自定义连接器 ==')
print(f'服务器名称=shared-memory  传输类型=HTTP  服务器URL={url}')
print(f'自定义 Headers：Authorization = {bearer}')
print('\n== 智谱 Managed Agents：Agent 定义 mcp_servers 只填 URL，令牌放 Vault ==')
print(json.dumps({'type': 'url', 'name': 'shared-memory', 'url': url}, ensure_ascii=False))
print(f'Vault 凭据：类型 static_bearer，mcp_server_url={url}，token={token}')
PY
