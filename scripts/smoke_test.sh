#!/usr/bin/env bash
set -euo pipefail
REPO_DIR=$(cd "$(dirname "$0")/.." && pwd)
cd "$REPO_DIR"
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

API_PORT=${API_PORT:-18080}
BASE=${BASE_URL:-${PUBLIC_BASE_URL:-http://127.0.0.1:${API_PORT}}${PUBLIC_PATH_PREFIX:-}}
BASE=${BASE%/}
: "${MCP_AUTH_TOKEN:?MCP_AUTH_TOKEN must be set in .env or environment}"

STATUS=$(curl -sS -o /dev/null -w '%{http_code}' "$BASE/api/tools")
test "$STATUS" = 401
curl -fsS "$BASE/live"
printf '\n'
curl -fsS "$BASE/health" -H "Authorization: Bearer $MCP_AUTH_TOKEN"
printf '\n'
curl -fsS -X POST "$BASE/api/memories" \
  -H "Authorization: Bearer $MCP_AUTH_TOKEN" -H 'Content-Type: application/json' \
  -d '{"type":"fact","summary":"Deployment smoke test","source_agent":"deploy-test"}'
printf '\n'
curl -fsS -X POST "$BASE/api/memories/search" \
  -H "Authorization: Bearer $MCP_AUTH_TOKEN" -H 'Content-Type: application/json' \
  -d '{"query":"deployment smoke test","limit":5}'
printf '\nsmoke_ok\n'
