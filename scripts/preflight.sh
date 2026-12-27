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

PGUSER=${PGUSER:-shared_memory}

hostname
id
docker --version
docker compose version
printf '\n== containers ==\n'
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
printf '\n== networks ==\n'
docker network ls
if command -v ss >/dev/null 2>&1; then
  printf '\n== listening ports ==\n'
  ss -lntp
fi
printf '\n== PostgreSQL ==\n'
if [ -n "${PG_CONTAINER:-}" ]; then
  docker exec "$PG_CONTAINER" psql -U "$PGUSER" -d postgres -c 'SELECT current_user, version();'
else
  docker compose exec -T postgres psql -U "$PGUSER" -d postgres -c 'SELECT current_user, version();'
fi
printf '\nNo secrets are printed by this script.\n'
